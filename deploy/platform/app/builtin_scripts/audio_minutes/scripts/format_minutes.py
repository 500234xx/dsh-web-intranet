#!/usr/bin/env python3
"""说话人分离（diarized_json）对话稿清洗合并与 GB/T 9704 会议纪要联动生成脚本。"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

FILLER_RE = re.compile(r"(?:(?<=^)|(?<=[\s，。！？、]))(?:呃+|嗯+|啊+|那个啥|就是说)(?=[，。！？、\s]|$)")


def _fmt_mmss(seconds: float) -> str:
    sec = max(0, int(round(float(seconds or 0.0))))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}" if h > 0 else f"{m:02d}:{s:02d}"


def _clean_utterance(raw_text: str) -> str:
    txt = re.sub(r"\s+", " ", str(raw_text or "").strip())
    txt = FILLER_RE.sub("", txt).strip(" ，、")
    if txt and txt[-1] not in "。！？；…":
        txt += "。"
    return txt


def normalize_segments(data: dict | list, speaker_map: dict[str, str]) -> list[dict]:
    if isinstance(data, list):
        raw_segs = data
    elif isinstance(data, dict):
        raw_segs = data.get("segments") or data.get("utterances") or data.get("sentences") or []
        if not raw_segs and data.get("text"):
            raw_segs = [{"speaker": "SPEAKER_00", "start": 0.0, "end": 0.0, "text": str(data["text"])}]
    else:
        raise ValueError("不支持的说话人分离 JSON 顶层结构")

    speaker_auto_index: dict[str, str] = {}
    merged: list[dict] = []
    for item in raw_segs:
        if not isinstance(item, dict):
            continue
        cleaned = _clean_utterance(str(item.get("text") or item.get("transcript") or ""))
        if not cleaned:
            continue
        raw_spk = str(item.get("speaker") or item.get("speaker_id") or "SPEAKER_00").strip()
        if raw_spk in speaker_map:
            spk_label = speaker_map[raw_spk]
        else:
            if raw_spk not in speaker_auto_index:
                speaker_auto_index[raw_spk] = f"发言人{len(speaker_auto_index) + 1}"
            spk_label = speaker_auto_index[raw_spk]
        start_s = float(item.get("start") if item.get("start") is not None else item.get("start_time") or 0.0)
        end_s = float(item.get("end") if item.get("end") is not None else item.get("end_time") or start_s)

        if merged and merged[-1]["speaker"] == spk_label and (start_s - merged[-1]["end"] <= 15.0):
            merged[-1]["end"] = max(merged[-1]["end"], end_s)
            merged[-1]["text"] = merged[-1]["text"].rstrip("。") + "，" + cleaned
        else:
            merged.append({"speaker": spk_label, "start": start_s, "end": end_s, "text": cleaned})
    if not merged:
        raise ValueError("对话稿清洗后无有效发言内容")
    return merged


def build_minutes_docx_spec(
    *,
    title: str,
    date_str: str,
    host: str,
    location: str,
    turns: list[dict],
    decisions: list[str],
    action_rows: list[list[str]],
) -> dict:
    speakers_ordered = list(dict.fromkeys(t["speaker"] for t in turns))
    meta_parts = []
    if date_str:
        meta_parts.append(f"会议时间：{date_str}")
    if location:
        meta_parts.append(f"会议地点：{location}")
    if host:
        meta_parts.append(f"主持人：{host}")
    meta_parts.append(f"参会发言人员：{'、'.join(speakers_ordered)}")

    blocks: list[dict] = [
        {"type": "paragraph", "text": "；".join(meta_parts) + "。"},
        {"type": "heading", "level": 1, "text": "一、会议发言要点摘录"},
    ]
    for turn in turns:
        ts_tag = f"（{_fmt_mmss(turn['start'])}）" if turn["start"] > 0 or turn["end"] > 0 else ""
        blocks.append(
            {
                "type": "paragraph",
                "runs": [
                    {"text": f"{turn['speaker']}{ts_tag}：", "bold": True},
                    {"text": turn["text"]},
                ],
            }
        )

    if decisions:
        blocks.append({"type": "heading", "level": 1, "text": "二、会议议定事项"})
        for idx, dec in enumerate(decisions, start=1):
            blocks.append({"type": "paragraph", "text": f"（{idx}）{dec.rstrip('。；')}。"})

    if action_rows:
        sec_no = "三" if decisions else "二"
        blocks.append({"type": "heading", "level": 1, "text": f"{sec_no}、重点任务分工表"})
        blocks.append(
            {
                "type": "table",
                "headers": ["序号", "任务事项", "责任人/部门", "完成时限"],
                "widths": [1, 4, 2, 2],
                "rows": action_rows,
            }
        )

    return {"title": title, "blocks": blocks}


def _find_build_docx_script() -> Path | None:
    here = Path(__file__).resolve()
    candidates = [
        Path.home() / ".dsh" / "skills" / "skill-sgcc-word" / "scripts" / "build_docx.py",
        here.parents[2] / "sgcc_word" / "scripts" / "build_docx.py",
        here.parents[2] / "skill-sgcc-word" / "scripts" / "build_docx.py",
    ]
    for c in candidates:
        if c.is_file():
            return c
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description="说话人分离对话稿清洗与 GB/T 9704 会议纪要结构生成")
    ap.add_argument("--input", required=True, help="说话人分离 JSON 文件路径")
    ap.add_argument("--title", default="专题工作会议纪要", help="会议纪要标题")
    ap.add_argument("--date", default="", help="会议日期（如 2026年12月4日）")
    ap.add_argument("--host", default="", help="会议主持人")
    ap.add_argument("--location", default="", help="会议地点")
    ap.add_argument("--speaker-map", default="{}", help="说话人编号映射 JSON，如 '{\"SPEAKER_00\":\"张主任\"}'")
    ap.add_argument("--decisions", default="", help="议定事项列表（分号 ; 分隔）")
    ap.add_argument("--out-json", default="", help="输出供 build_docx.py 使用的纪要结构 JSON 路径")
    ap.add_argument("--out-transcript", default="", help="输出清洗后的时间戳发言实录 Markdown 路径")
    ap.add_argument("--out-docx", default="", help="可选：直接联动 build_docx.py 生成标准国网版式 .docx 路径")
    args = ap.parse_args()

    raw_data = json.loads(Path(args.input).expanduser().read_text(encoding="utf-8-sig"))
    spk_map = json.loads(args.speaker_map) if args.speaker_map.strip() else {}
    if not isinstance(spk_map, dict):
        raise ValueError("--speaker-map 必须为 JSON 对象")

    turns = normalize_segments(raw_data, {str(k): str(v) for k, v in spk_map.items()})
    decisions = [d.strip() for d in args.decisions.replace("；", ";").split(";") if d.strip()]
    action_rows = [[str(i), d, "-", "按期推进"] for i, d in enumerate(decisions, start=1)] if decisions else []

    docx_spec = build_minutes_docx_spec(
        title=args.title.strip() or "专题工作会议纪要",
        date_str=args.date.strip(),
        host=args.host.strip(),
        location=args.location.strip(),
        turns=turns,
        decisions=decisions,
        action_rows=action_rows,
    )

    if args.out_transcript:
        tr_path = Path(args.out_transcript).expanduser().resolve()
        tr_path.parent.mkdir(parents=True, exist_ok=True)
        md_lines = [f"# {docx_spec['title']}（发言实录）", ""]
        for t in turns:
            md_lines.append(f"- **[{_fmt_mmss(t['start'])} - {_fmt_mmss(t['end'])}] {t['speaker']}**：{t['text']}")
        tr_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    if args.out_json:
        j_path = Path(args.out_json).expanduser().resolve()
        j_path.parent.mkdir(parents=True, exist_ok=True)
        j_path.write_text(json.dumps(docx_spec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    docx_out_str = ""
    if args.out_docx:
        builder = _find_build_docx_script()
        if builder is None:
            raise FileNotFoundError("未找到 skill-sgcc-word/scripts/build_docx.py，请先输出 --out-json")
        out_docx_path = Path(args.out_docx).expanduser().resolve()
        with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8", delete=False) as tf:
            json.dump(docx_spec, tf, ensure_ascii=False, indent=2)
            tmp_spec_path = Path(tf.name)
        try:
            subprocess.run(
                [
                    sys.executable,
                    str(builder),
                    "build",
                    "--input",
                    str(tmp_spec_path),
                    "--output",
                    str(out_docx_path),
                    "--overwrite",
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            docx_out_str = str(out_docx_path)
        finally:
            tmp_spec_path.unlink(missing_ok=True)

    summary = {
        "title": docx_spec["title"],
        "speaker_count": len({t["speaker"] for t in turns}),
        "merged_turn_count": len(turns),
        "decision_count": len(decisions),
        "out_transcript": str(Path(args.out_transcript).resolve()) if args.out_transcript else "",
        "out_json": str(Path(args.out_json).resolve()) if args.out_json else "",
        "out_docx": docx_out_str,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"会议纪要整理失败: {exc}", file=sys.stderr)
        sys.exit(1)
