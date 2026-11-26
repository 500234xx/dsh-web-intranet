import React, { useMemo } from 'react';
import { Button, Input } from '@dsh-web/ui';

function parseCsvGrid(csvText) {
  const lines = String(csvText || '')
    .replace(/\r\n/g, '\n')
    .split('\n')
    .filter((l, i, arr) => i < arr.length - 1 || l.trim() !== '');
  if (!lines.length) {
    return [
      ['列名 1', '列名 2', '列名 3'],
      ['', '', ''],
    ];
  }
  const rows = lines.map((line) => {
    const out = [];
    let cur = '';
    let inQuotes = false;
    for (let i = 0; i < line.length; i += 1) {
      const ch = line[i];
      if (ch === '"') {
        if (inQuotes && line[i + 1] === '"') {
          cur += '"';
          i += 1;
        } else {
          inQuotes = !inQuotes;
        }
      } else if (ch === ',' && !inQuotes) {
        out.push(cur);
        cur = '';
      } else {
        cur += ch;
      }
    }
    out.push(cur);
    return out;
  });
  const cols = Math.max(1, ...rows.map((r) => r.length));
  return rows.map((r) => {
    const copy = [...r];
    while (copy.length < cols) copy.push('');
    return copy;
  });
}

function serializeCsvGrid(grid) {
  return grid
    .map((row) =>
      row
        .map((cell) => {
          const s = String(cell ?? '');
          if (/[",\n]/.test(s)) return `"${s.replace(/"/g, '""')}"`;
          return s;
        })
        .join(','),
    )
    .join('\n');
}

export function CsvEditor({ value, onChange, readOnly = false }) {
  const grid = useMemo(() => parseCsvGrid(value), [value]);

  const updateCell = (rIdx, cIdx, val) => {
    const next = grid.map((r, ri) => (ri === rIdx ? r.map((c, ci) => (ci === cIdx ? val : c)) : [...r]));
    onChange(serializeCsvGrid(next));
  };

  const addRow = () => {
    const cols = grid[0] ? grid[0].length : 3;
    const next = [...grid, Array.from({ length: cols }, () => '')];
    onChange(serializeCsvGrid(next));
  };

  const addCol = () => {
    const next = grid.map((r, ri) => [...r, ri === 0 ? `列名 ${r.length + 1}` : '']);
    onChange(serializeCsvGrid(next));
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }} data-testid="library-csv-editor">
      {!readOnly ? (
        <div style={{ display: 'flex', gap: 8 }}>
          <Button size="sm" variant="secondary" icon="plus" onClick={addRow}>
            新增行
          </Button>
          <Button size="sm" variant="secondary" icon="plus" onClick={addCol}>
            新增列
          </Button>
        </div>
      ) : null}

      <div className="q-table-wrap">
        <table className="q-table q-table--compact">
          <thead>
            <tr>
              {(grid[0] || []).map((cell, cIdx) => (
                <th key={cIdx}>
                  {readOnly ? (
                    cell || `列 ${cIdx + 1}`
                  ) : (
                    <Input
                      size="sm"
                      value={cell}
                      onChange={(e) => updateCell(0, cIdx, e.target.value)}
                    />
                  )}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {grid.slice(1).map((row, rOffset) => {
              const rIdx = rOffset + 1;
              return (
                <tr key={rIdx} className="q-row">
                  {row.map((cell, cIdx) => (
                    <td key={cIdx}>
                      {readOnly ? (
                        cell
                      ) : (
                        <Input
                          size="sm"
                          value={cell}
                          onChange={(e) => updateCell(rIdx, cIdx, e.target.value)}
                        />
                      )}
                    </td>
                  ))}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
