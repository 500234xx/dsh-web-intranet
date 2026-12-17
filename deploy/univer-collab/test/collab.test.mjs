import assert from 'node:assert/strict';
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import zlib from 'node:zlib';

import { JSONX } from '@univerjs/core';
import { WebSocket } from 'ws';
import * as Y from 'yjs';

import { createCollabRuntime } from '../server.mjs';
import {
  SCHEMA_VERSION,
  legacyBlocksToUniverDoc,
  legacySheetsToUniverWorkbook,
  normalizeCollabStateToV2,
} from '../shared/doc-schema.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PUBLIC_DIR = path.resolve(HERE, '..', 'public');

function httpRequest(port, reqPath, { method = 'GET', headers = {}, body = null } = {}) {
  return new Promise((resolve, reject) => {
    const req = http.request(
      { host: '127.0.0.1', port, path: reqPath, method, headers },
      (res) => {
        const chunks = [];
        res.on('data', (c) => chunks.push(c));
        res.on('end', () => {
          resolve({
            status: res.statusCode,
            headers: res.headers,
            buf: Buffer.concat(chunks),
          });
        });
      },
    );
    req.on('error', reject);
    if (body !== null) req.write(body);
    req.end();
  });
}

function connectWs(url, headers = {}) {
  return new Promise((resolve, reject) => {
    const ws = new WebSocket(url, { headers });
    const inbox = [];
    const waiters = [];
    ws.on('message', (data) => {
      const msg = JSON.parse(data.toString('utf8'));
      const waiter = waiters.shift();
      if (waiter) waiter(msg);
      else inbox.push(msg);
    });
    ws.nextMsg = (predicate = null, timeoutMs = 4000) =>
      new Promise((res, rej) => {
        for (let i = 0; i < inbox.length; i += 1) {
          if (!predicate || predicate(inbox[i])) {
            return res(inbox.splice(i, 1)[0]);
          }
        }
        const timer = setTimeout(() => rej(new Error('WS message timeout')), timeoutMs);
        const onIncoming = (msg) => {
          if (!predicate || predicate(msg)) {
            clearTimeout(timer);
            res(msg);
          } else {
            inbox.push(msg);
            waiters.push(onIncoming);
          }
        };
        waiters.push(onIncoming);
      });
    ws.on('open', () => resolve(ws));
    ws.on('error', reject);
  });
}

test('schema migration: legacy v1 blocks and sheets convert cleanly to Schema v2', () => {
  const v1Doc = {
    kind: 'docx',
    title: '重点工作月报.docx',
    blocks: [
      { id: 'b1', type: 'heading', level: 1, text: '综合管理部月报' },
      { id: 'b2', type: 'paragraph', text: '总体进度正常。' },
      {
        id: 'b3',
        type: 'table',
        rows: [
          ['序号', '重点工作', '进展'],
          ['1', '平台底座升级', '已完成'],
        ],
      },
    ],
  };
  const docData = legacyBlocksToUniverDoc(v1Doc, 'doc-1', '重点工作月报.docx');
  assert.ok(docData?.body?.dataStream.includes('综合管理部月报'));
  assert.ok(docData?.body?.dataStream.includes('平台底座升级'));
  assert.equal(Object.keys(docData?.tableSource || {}).length, 1);

  const v2Doc = normalizeCollabStateToV2(v1Doc, 'docx', 'doc-1', '重点工作月报.docx');
  assert.equal(v2Doc.schemaVersion, SCHEMA_VERSION);
  assert.equal(v2Doc.kind, 'docx');
  assert.ok(v2Doc.univerDoc?.body?.dataStream.includes('平台底座升级'));

  const v1Sheet = {
    kind: 'xlsx',
    title: '月度台账.xlsx',
    sheets: [
      {
        name: '汇总',
        rows: [
          ['部门', '数值'],
          ['研发部', 10],
          ['合计', '=SUM(B2:B2)'],
        ],
        merges: ['A1:B1'],
      },
    ],
  };
  const wbData = legacySheetsToUniverWorkbook(v1Sheet, 'wb-1', '月度台账.xlsx');
  const firstSheetId = wbData.sheetOrder[0];
  const sheetObj = wbData.sheets[firstSheetId];
  assert.equal(sheetObj.name, '汇总');
  assert.equal(sheetObj.cellData[2][1].f, '=SUM(B2:B2)');
  assert.equal(sheetObj.mergeData.length, 1);

  const v2Sheet = normalizeCollabStateToV2(v1Sheet, 'xlsx', 'wb-1', '月度台账.xlsx');
  assert.equal(v2Sheet.schemaVersion, SCHEMA_VERSION);
  assert.equal(v2Sheet.kind, 'xlsx');
});

test('offline bundle audit: zero @univerjs-pro and zero external example.com URLs', () => {
  for (const fname of ['collab-docs.js', 'collab-docs.css', 'collab-sheets.js', 'collab-sheets.css']) {
    const full = path.join(PUBLIC_DIR, fname);
    assert.ok(fs.existsSync(full), `Missing built artifact: ${fname}`);
    const txt = fs.readFileSync(full, 'utf8');
    assert.equal(txt.includes('@univerjs-pro'), false, `${fname} must not contain @univerjs-pro`);
    assert.equal(txt.includes('example.com/a-b.svg'), false, `${fname} must strip dummy external URL`);
  }
});

test('runtime: legacy v1 room auto-migration, Docs concurrent JSONX OT convergence, readonly/locked guard & embedded UI', async () => {
  const dataDir = fs.mkdtempSync(path.join(os.tmpdir(), 'univer-collab-test-'));
  // Seed a legacy v1 persisted room JSON on disk before starting runtime
  const legacyId = 'clb_legacy_v1_room';
  fs.writeFileSync(
    path.join(dataDir, `${legacyId}.json`),
    JSON.stringify({
      collab_id: legacyId,
      doc_type: 'docx',
      title: '历史旧房.docx',
      rev: 4,
      locked: false,
      state: {
        kind: 'docx',
        title: '历史旧房.docx',
        blocks: [{ id: 'p1', type: 'paragraph', text: '原始段落内容' }],
      },
    }),
    'utf8',
  );

  const runtime = createCollabRuntime({ dataDir, internalToken: 'unit-test-secret', platformUrl: '' });
  await new Promise((resolve) => runtime.server.listen(0, '127.0.0.1', resolve));
  const { port } = runtime.server.address();
  const authH = { 'x-dsh-internal-token': 'unit-test-secret' };

  try {
    // 1. Legacy v1 room auto-migrates to Schema v2 on init/open
    const rInitLegacy = await httpRequest(port, `/internal/rooms/${legacyId}/init`, {
      method: 'POST',
      headers: { ...authH, 'content-type': 'application/json' },
      body: JSON.stringify({ doc_type: 'docx', title: '历史旧房.docx' }),
    });
    assert.equal(rInitLegacy.status, 200);

    const rLegacy = await httpRequest(port, `/internal/rooms/${legacyId}/state`, { headers: authH });
    assert.equal(rLegacy.status, 200);
    const legacyJson = JSON.parse(rLegacy.buf.toString('utf8'));
    assert.equal(legacyJson.state.schemaVersion, SCHEMA_VERSION);
    assert.ok(legacyJson.state.univerDoc.body.dataStream.includes('原始段落内容'));

    // 2. Embedded header suppression vs standalone header
    const rStandalone = await httpRequest(port, `/internal/view/${legacyId}`, {
      headers: { ...authH, 'x-dsh-user': 'alice', 'x-dsh-collab-role': 'editor' },
    });
    assert.equal(rStandalone.status, 200);
    assert.ok(rStandalone.buf.toString('utf8').includes('<body class="">'));

    const rEmbedded = await httpRequest(port, `/internal/view/${legacyId}?embedded=1`, {
      headers: { ...authH, 'x-dsh-user': 'alice', 'x-dsh-collab-role': 'editor', 'x-dsh-embedded': '1' },
    });
    assert.equal(rEmbedded.status, 200);
    const embHtml = rEmbedded.buf.toString('utf8');
    assert.ok(embHtml.includes('<body class="is-embedded">'));
    assert.ok(embHtml.includes('collab-docs.js'));

    // 3. Asset gzip + ETag 304 caching
    const rAsset = await httpRequest(port, '/internal/assets/collab-shell.css', {
      headers: { ...authH, 'accept-encoding': 'gzip' },
    });
    assert.equal(rAsset.status, 200);
    assert.equal(rAsset.headers['content-encoding'], 'gzip');
    assert.ok(rAsset.headers.etag);
    const unzipped = zlib.gunzipSync(rAsset.buf).toString('utf8');
    assert.ok(unzipped.includes('.collab-header'));
    const r304 = await httpRequest(port, '/internal/assets/collab-shell.css', {
      headers: { ...authH, 'if-none-match': rAsset.headers.etag },
    });
    assert.equal(r304.status, 304);

    // 4. Two concurrent editors send conflicting JSONX ops at the same base_rev -> OT converges cleanly
    const otRoomId = 'clb_ot_docs';
    const seedState = normalizeCollabStateToV2(
      { kind: 'docx', title: '并发测试.docx', blocks: [{ id: 'p1', type: 'paragraph', text: 'ABCDEF' }] },
      'docx',
      'doc-ot',
      '并发测试.docx',
    );
    const rCreate = await httpRequest(port, `/internal/rooms/${otRoomId}/init`, {
      method: 'POST',
      headers: { ...authH, 'content-type': 'application/json' },
      body: JSON.stringify({ doc_type: 'docx', title: '并发测试.docx', state: seedState }),
    });
    assert.equal(rCreate.status, 200);

    const wsA = await connectWs(`ws://127.0.0.1:${port}/internal/ws/${otRoomId}`, {
      ...authH,
      'x-dsh-user': 'alice',
      'x-dsh-real-name': encodeURIComponent('张爱丽'),
      'x-dsh-collab-role': 'editor',
    });
    const wsB = await connectWs(`ws://127.0.0.1:${port}/internal/ws/${otRoomId}`, {
      ...authH,
      'x-dsh-user': 'bob',
      'x-dsh-real-name': encodeURIComponent('李伯文'),
      'x-dsh-collab-role': 'editor',
    });
    const wsViewer = await connectWs(`ws://127.0.0.1:${port}/internal/ws/${otRoomId}`, {
      ...authH,
      'x-dsh-user': 'carol',
      'x-dsh-real-name': encodeURIComponent('只读用户'),
      'x-dsh-collab-role': 'viewer',
    });

    const initA = await wsA.nextMsg((m) => m.type === 'init');
    const initB = await wsB.nextMsg((m) => m.type === 'init');
    await wsViewer.nextMsg((m) => m.type === 'init');
    assert.equal(initA.rev, initB.rev);
    assert.equal(initA.yjs_state_b64, null);
    const baseRev = initA.rev;

    // 畸形百分号编码 URI 必须返回 400 而非抛出未捕获 URIError 崩溃
    const rBadUri = await httpRequest(port, '/internal/view/%E0%A4%A', { headers: authH });
    assert.equal(rBadUri.status, 400);

    // Alice inserts "11" at offset 0 ("11ABCDEF"), Bob concurrently inserts "99" at offset 6 ("ABCDEF99") based on SAME baseRev!
    const opA = JSONX.getInstance().editOp(
      [{ t: 'i', body: { dataStream: '11' }, len: 2 }],
      ['body'],
    );
    const opB = JSONX.getInstance().editOp(
      [{ t: 'r', len: 6 }, { t: 'i', body: { dataStream: '99' }, len: 2 }],
      ['body'],
    );

    wsA.send(JSON.stringify({ type: 'doc_op', op_id: 'op-a1', base_rev: baseRev, actions: opA }));
    wsB.send(JSON.stringify({ type: 'doc_op', op_id: 'op-b1', base_rev: baseRev, actions: opB }));

    const ackA = await wsA.nextMsg((m) => m.type === 'ack' && m.op_id === 'op-a1');
    const ackB = await wsB.nextMsg((m) => m.type === 'ack' && m.op_id === 'op-b1');
    assert.ok(ackA.rev >= baseRev + 1);
    assert.ok(ackB.rev >= baseRev + 2);

    // 过期 base_rev 的 doc_snapshot_sync 必须被拒并回传 doc_resync，绝不静默覆盖并发修改
    wsA.send(
      JSON.stringify({
        type: 'doc_snapshot_sync',
        op_id: 'snap-stale',
        base_rev: baseRev,
        doc_snapshot: seedState.univerDoc,
      }),
    );
    const staleResync = await wsA.nextMsg((m) => m.type === 'doc_resync' && m.reason === 'stale_snapshot');
    assert.equal(staleResync.rev, ackB.rev);

    // 客户端主动请求 doc_resync_request 应立刻收到权威快照
    wsB.send(JSON.stringify({ type: 'doc_resync_request' }));
    const reqResync = await wsB.nextMsg((m) => m.type === 'doc_resync' && m.reason === 'client_request');
    assert.equal(reqResync.rev, ackB.rev);

    // Viewer write must be rejected with error and NOT mutate state
    wsViewer.send(JSON.stringify({ type: 'doc_op', op_id: 'op-v1', base_rev: ackB.rev, actions: opA }));
    const errV = await wsViewer.nextMsg((m) => m.type === 'error');
    assert.equal(errV.code, 'read_only');

    // Lock room via control API -> editor write must now be rejected with room_locked
    const rLock = await httpRequest(port, `/internal/rooms/${otRoomId}/control`, {
      method: 'POST',
      headers: { ...authH, 'content-type': 'application/json' },
      body: JSON.stringify({ locked: true }),
    });
    assert.equal(rLock.status, 200);
    wsA.send(JSON.stringify({ type: 'doc_op', op_id: 'op-a-locked', base_rev: ackB.rev, actions: opA }));
    const errL = await wsA.nextMsg((m) => m.type === 'error');
    assert.equal(errL.code, 'room_locked');

    const rFinal = await httpRequest(port, `/internal/rooms/${otRoomId}/state`, { headers: authH });
    const finalJson = JSON.parse(rFinal.buf.toString('utf8'));
    const finalText = finalJson.state.univerDoc.body.dataStream.replace(/[\r\n]/g, '');
    assert.equal(finalText, '11ABCDEF99');

    // 5. Sheets Yjs CRDT concurrent convergence
    const shRoomId = 'clb_crdt_sheets';
    const seedWb = normalizeCollabStateToV2(
      { kind: 'xlsx', title: '台账.xlsx', sheets: [{ name: 'Sheet1', rows: [['项目', '值'], ['A', 10], ['B', 20]] }] },
      'xlsx',
      'wb-crdt',
      '台账.xlsx',
    );
    const rShInit = await httpRequest(port, `/internal/rooms/${shRoomId}/init`, {
      method: 'POST',
      headers: { ...authH, 'content-type': 'application/json' },
      body: JSON.stringify({ doc_type: 'xlsx', title: '台账.xlsx', state: seedWb }),
    });
    assert.equal(rShInit.status, 200);

    const wsS1 = await connectWs(`ws://127.0.0.1:${port}/internal/ws/${shRoomId}`, {
      ...authH,
      'x-dsh-user': 'alice',
      'x-dsh-collab-role': 'editor',
    });
    const wsS2 = await connectWs(`ws://127.0.0.1:${port}/internal/ws/${shRoomId}`, {
      ...authH,
      'x-dsh-user': 'bob',
      'x-dsh-collab-role': 'editor',
    });
    const sInit1 = await wsS1.nextMsg((m) => m.type === 'init');
    await wsS2.nextMsg((m) => m.type === 'init');

    const y1 = new Y.Doc();
    const y2 = new Y.Doc();
    Y.applyUpdate(y1, Buffer.from(sInit1.yjs_state_b64, 'base64'));
    Y.applyUpdate(y2, Buffer.from(sInit1.yjs_state_b64, 'base64'));
    const sheetOrder = y1.getArray('sheetOrder').toArray();
    const shId = sheetOrder[0];
    const upd1 = [];
    const upd2 = [];
    y1.on('update', (u) => upd1.push(u));
    y2.on('update', (u) => upd2.push(u));
    y1.getMap('sheets').get(shId).get('cells').set('1:1', JSON.stringify({ v: 111, t: 2 }));
    y2.getMap('sheets').get(shId).get('cells').set('2:1', JSON.stringify({ v: 222, t: 2 }));

    wsS1.send(JSON.stringify({ type: 'yjs_update', update_b64: Buffer.from(upd1[0]).toString('base64') }));
    wsS2.send(JSON.stringify({ type: 'yjs_update', update_b64: Buffer.from(upd2[0]).toString('base64') }));
    await wsS1.nextMsg((m) => m.type === 'yjs_update');
    await wsS2.nextMsg((m) => m.type === 'yjs_update');

    const rShFinal = await httpRequest(port, `/internal/rooms/${shRoomId}/state`, { headers: authH });
    const shFinal = JSON.parse(rShFinal.buf.toString('utf8')).state.univerWorkbook.sheets[shId];
    assert.equal(shFinal.cellData[1][1].v, 111);
    assert.equal(shFinal.cellData[2][1].v, 222);

    wsA.close();
    wsB.close();
    wsViewer.close();
    wsS1.close();
    wsS2.close();
  } finally {
    runtime.wss.clients.forEach((ws) => ws.terminate());
    runtime.server.closeAllConnections?.();
    await new Promise((resolve) => runtime.server.close(resolve));
    fs.rmSync(dataDir, { recursive: true, force: true });
  }
});
