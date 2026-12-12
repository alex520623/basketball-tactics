"""Local store for user confirmations of named-play candidates and prediction answers.

Records are appended, never rewritten; the latest record per (clip_id, candidate_id) is the
current answer. Nothing here changes tracking data, candidates or model behaviour.
"""

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import threading

SCHEMA_VERSION = "1.0.0"
PATTERNS = ("horns", "floppy", "elevator", "flex", "chicago", "spain_pnr", "princeton", "triangle", "motion")
ANSWERS = ("yes", "no", "unsure")
ANSWER_SOURCES = ("confirmed", "corrected", "unconfirmed")
ID = re.compile(r"[A-Za-z0-9_-]{1,160}")
PLAYER = re.compile(r"[A-Za-z0-9_-]{1,40}")
ROLE = re.compile(r"[a-z0-9_]{1,40}")
MAX_NOTE = 200
MAX_OPTION = 160
MAX_RECORDS = 50_000


class AnnotationError(ValueError):
    pass


def _check(condition, message):
    if not condition:
        raise AnnotationError(message)


def _frames(value, count, frame_count):
    _check(isinstance(value, list) and len(value) == count and all(type(v) is int for v in value), "步驟邊界格式不符")
    _check(all(0 <= v < frame_count for v in value), "步驟邊界超出片段範圍")
    _check(all(a < b for a, b in zip(value, value[1:])), "步驟邊界必須依序遞增")
    return list(value)


def _roles(value, *, keys=None):
    _check(isinstance(value, dict) and 0 < len(value) <= 10, "角色格式不符")
    _check(all(isinstance(k, str) and ROLE.fullmatch(k) and isinstance(v, str) and PLAYER.fullmatch(v) for k, v in value.items()),
           "角色格式不符")
    _check(len(set(value.values())) == len(value), "同一名球員不能擔任兩個角色")
    if keys is not None:
        _check(set(value) == set(keys), "角色必須與系統預測相同")
    return dict(value)


def validate_annotation(body, frame_counts):
    _check(isinstance(body, dict), "標註格式不符")
    expected = {"clip_id", "candidate_id", "system", "answer", "corrected_pattern", "note", "step_starts", "roles"}
    _check(set(body) == expected, "標註欄位不符")
    clip_id, candidate_id = body["clip_id"], body["candidate_id"]
    _check(isinstance(clip_id, str) and clip_id in frame_counts, "找不到片段")
    _check(isinstance(candidate_id, str) and ID.fullmatch(candidate_id) and candidate_id.startswith(clip_id), "候選 ID 不符")
    system = body["system"]
    _check(isinstance(system, dict) and set(system) == {"pattern", "name", "variant", "step_starts", "roles"}, "系統預測欄位不符")
    _check(system["pattern"] in PATTERNS, "未知戰術")
    _check(all(isinstance(system[k], str) and 0 < len(system[k]) <= MAX_OPTION for k in ("name", "variant")), "系統預測名稱不符")
    _check(isinstance(system["step_starts"], list) and 0 < len(system["step_starts"]) <= 6, "步驟數不符")
    steps = _frames(system["step_starts"], len(system["step_starts"]), frame_counts[clip_id])
    roles = _roles(system["roles"])
    answer = body["answer"]
    _check(answer in ANSWERS, "答案只能是：是、不是、不確定")
    corrected = body["corrected_pattern"]
    if answer == "no":
        _check(corrected in PATTERNS + ("other",) and corrected != system["pattern"], "請選擇正確的戰術")
    else:
        _check(corrected is None, "只有答「不是」時才填正確戰術")
    note = body["note"]
    _check(isinstance(note, str) and len(note) <= MAX_NOTE, f"備註最多 {MAX_NOTE} 字")
    step_starts = body["step_starts"]
    if step_starts is not None:
        step_starts = _frames(step_starts, len(steps), frame_counts[clip_id])
        if step_starts == steps:
            step_starts = None
    edited_roles = body["roles"]
    if edited_roles is not None:
        edited_roles = _roles(edited_roles, keys=roles)
        if edited_roles == roles:
            edited_roles = None
    return {"clip_id": clip_id, "candidate_id": candidate_id,
            "system": {**system, "step_starts": steps, "roles": roles},
            "answer": answer, "corrected_pattern": corrected, "note": note.strip(),
            "step_starts": step_starts, "roles": edited_roles}


def validate_prediction(body, frame_counts):
    _check(isinstance(body, dict), "作答格式不符")
    expected = {"clip_id", "candidate_id", "options", "correct_index", "choice_index", "stop_ms", "response_ms", "answer_source"}
    _check(set(body) == expected, "作答欄位不符")
    _check(isinstance(body["clip_id"], str) and body["clip_id"] in frame_counts, "找不到片段")
    _check(isinstance(body["candidate_id"], str) and ID.fullmatch(body["candidate_id"])
           and body["candidate_id"].startswith(body["clip_id"]), "候選 ID 不符")
    options = body["options"]
    _check(isinstance(options, list) and len(options) == 3
           and all(isinstance(o, str) and 0 < len(o) <= MAX_OPTION for o in options), "選項格式不符")
    for key in ("correct_index", "choice_index"):
        _check(type(body[key]) is int and 0 <= body[key] < 3, "選項索引不符")
    _check(body["answer_source"] in ANSWER_SOURCES, "答案來源不符")
    for key in ("stop_ms", "response_ms"):
        _check(type(body[key]) is int and 0 <= body[key] <= 24 * 3600 * 1000, "時間格式不符")
    return {**body, "correct": body["choice_index"] == body["correct_index"]}


class AnnotationStore:
    """One JSON file, written atomically. Safe for the preview server's threads."""

    def __init__(self, path):
        self.path = Path(path)
        self._lock = threading.Lock()

    def read(self):
        with self._lock:
            return self._load()

    def _load(self):
        if not self.path.is_file():
            return {"schema_version": SCHEMA_VERSION, "annotations": [], "predictions": []}
        data = json.loads(self.path.read_text(encoding="utf-8"))
        if (data.get("schema_version") != SCHEMA_VERSION or not isinstance(data.get("annotations"), list)
                or not isinstance(data.get("predictions"), list)):
            raise AnnotationError("標註檔版本不符，未讀取")
        return data

    def _append(self, key, record):
        with self._lock:
            data = self._load()
            _check(len(data["annotations"]) + len(data["predictions"]) < MAX_RECORDS, "標註筆數已達上限")
            record = {**record, "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
            data[key].append(record)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_name(self.path.name + ".tmp")
            temporary.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(temporary, self.path)
            return record

    def add_annotation(self, body, frame_counts):
        return self._append("annotations", validate_annotation(body, frame_counts))

    def add_prediction(self, body, frame_counts):
        return self._append("predictions", validate_prediction(body, frame_counts))


def latest_annotations(records):
    latest = {}
    for record in records:
        latest[(record["clip_id"], record["candidate_id"])] = record
    return list(latest.values())
