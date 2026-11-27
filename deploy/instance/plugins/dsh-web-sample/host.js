// 示例插件宿主侧：注册一条需要登录的后端路由。
// connection.fetch 路由挂在共享 API 通道上，未认证的请求在到达 handler
// 之前就被拒（401），只有已登录用户的会话能进来。
import fs from 'node:fs';

export const name = 'dsh-web-sample';
export const inject = ['connection'];

const HOST_TOK_SYM = Symbol.for('dsh.hostHubToken');
function readHostHubToken() {
    if (typeof globalThis[HOST_TOK_SYM] === 'string' && globalThis[HOST_TOK_SYM]) {
        return globalThis[HOST_TOK_SYM];
    }
    let tok = '';
    const tokFile = process.env.DSH_HOST_HUB_TOKEN_FILE || '/tmp/.dsh-host-hub.tok';
    try {
        if (fs.existsSync(tokFile)) {
            tok = fs.readFileSync(tokFile, 'utf8').trim();
            try { fs.unlinkSync(tokFile); } catch {}
        }
    } catch {}
    if (!tok && process.env.JUPYTERHUB_API_TOKEN) {
        tok = String(process.env.JUPYTERHUB_API_TOKEN).trim();
        delete process.env.JUPYTERHUB_API_TOKEN;
    }
    if (tok) {
        Object.defineProperty(globalThis, HOST_TOK_SYM, {
            value: tok,
            writable: false,
            enumerable: false,
            configurable: false,
        });
    }
    return tok;
}

export function apply(ctx) {
    ctx.effect(
        () =>
            ctx.connection.fetch.register({
                path: '/api/dsh-web-sample/ping',
                methods: ['GET'],
                requestBody: 'buffered',
                fetch: async () =>
                    new Response(
                        JSON.stringify({
                            ok: true,
                            plugin: name,
                            at: new Date().toISOString(),
                        }),
                        { headers: { 'content-type': 'application/json' } },
                    ),
            }),
        'dsh-web-sample: /api/dsh-web-sample/ping',
    );

    // 实例侧调平台后端：用 JUPYTERHUB_API_TOKEN 自证，平台回查 hub
    // 得到的是令牌属主——返回 source: instance
    ctx.effect(
        () =>
            ctx.connection.fetch.register({
                path: '/api/dsh-web-sample/whoami-instance',
                methods: ['GET'],
                requestBody: 'buffered',
                fetch: async () => {
                    const base =
                        process.env.DSH_PLATFORM_URL ||
                        'http://platform:8000';
                    const token = readHostHubToken();
                    try {
                        const r = await fetch(`${base}/api/whoami`, {
                            headers: { authorization: `token ${token}` },
                        });
                        return new Response(await r.text(), {
                            status: r.status,
                            headers: {
                                'content-type': 'application/json',
                            },
                        });
                    } catch (e) {
                        return new Response(
                            JSON.stringify({ error: String(e) }),
                            {
                                status: 502,
                                headers: {
                                    'content-type': 'application/json',
                                },
                            },
                        );
                    }
                },
            }),
        'dsh-web-sample: /api/dsh-web-sample/whoami-instance',
    );
}
