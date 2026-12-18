"""Possession outcomes from NBA play-by-play, matched to clips by game clock.

The SportVU event id of a clip does not always name the play inside the clip (event windows
overlap), so rows are matched by period and game clock instead. For each tactic candidate the
outcome is the first ending row (made or missed shot, turnover, foul, violation) at or after the
candidate's last step and before the clip ends. Play-by-play clock strings have one-second
resolution, so clip times derived from them are approximate.

    python -m basketball_tactics.outcomes --data-dir outputs/demo-library --pbp data/raw/pbp-2015-16/2015-16_pbp.csv
"""
import argparse
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
import re

from basketball_tactics.s3_facts import ROLE_NAMES

SCHEMA_VERSION = "1.0.0"
RESULTS = {"1": ("made", "命中"), "2": ("missed", "未進"), "5": ("turnover", "失誤"), "6": ("foul", "犯規"), "7": ("violation", "違例")}
# Checked in order; the first match names the shot. 3PT is added in front separately.
SHOT_KINDS = (("Dunk", "灌籃"), ("Tip", "補籃"), ("Finger Roll", "挑籃"), ("Layup", "上籃"), ("Hook", "勾射"),
              ("Floating", "拋投"), ("Fadeaway", "後仰跳投"), ("Step Back", "後撤步跳投"), ("Pullup", "急停跳投"),
              ("Turnaround", "轉身跳投"), ("Jump Shot", "跳投"))


def team_id(value):
    """The CSV writes team ids as floats ("1610612747.0")."""
    return str(int(float(value))) if value not in ("", None) else ""


def clock_seconds(text):
    minutes, seconds = text.split(":")
    return int(minutes) * 60 + int(seconds)


def shot_kind(description):
    kind = next((label for key, label in SHOT_KINDS if key.lower() in description.lower()), "出手")
    return ("三分" if "3PT" in description else "") + kind


def load_pbp(path, game_ids):
    """Rows of the given games, keyed by game id, in source order."""
    games = {}
    with open(path, encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            game = row["GAME_ID"].zfill(10)
            if game in game_ids:
                games.setdefault(game, []).append(row)
    for rows in games.values():
        rows.sort(key=lambda r: int(r["EVENTNUM"]))
    return games


def player_names(clip):
    """Surname unless two players share it, as in the S3 facts."""
    surnames = Counter(p.get("last_name") for p in clip["players"])
    return {p["player_id"]: p["last_name"] if p.get("last_name") and surnames[p["last_name"]] == 1 else
            " ".join(filter(None, (p.get("first_name"), p.get("last_name")))) for p in clip["players"]}


def clip_time_s(clip, clock_s):
    """First clip time at which the game clock is inside the play-by-play second."""
    frame = next((f for f in clip["frames"] if f.get("game_clock_s") is not None and f["game_clock_s"] < clock_s + 1), None)
    return None if frame is None else round(frame["t_ms"] / 1000, 1)


def candidate_outcome(clip, candidate, rows):
    frames = clip["frames"]
    clocks = [f["game_clock_s"] for f in frames if f.get("game_clock_s") is not None]
    period = frames[0]["period"]
    last = frames[candidate["range"]["end_frame_index"]]
    last_s, last_clock = last["t_ms"] / 1000, last["game_clock_s"]
    end_clock = min(clocks)
    names = player_names(clip)
    roles = {r["player_id"]: key for key, r in candidate["roles"].items()}
    for row in rows:
        second = clock_seconds(row["PCTIMESTRING"])
        if int(row["PERIOD"]) != period or row["EVENTMSGTYPE"] not in RESULTS:
            continue
        # The row's second must reach the last step and start before the clip ends.
        if not (second <= last_clock and second + 1 > end_clock):
            continue
        result, label = RESULTS[row["EVENTMSGTYPE"]]
        description = next(filter(None, (row["HOMEDESCRIPTION"], row["VISITORDESCRIPTION"], row["NEUTRALDESCRIPTION"])), "")
        actions = {"made": ("出手", "助攻"), "missed": ("出手", None), "turnover": ("失誤", "抄截"),
                   "foul": ("犯規", "被犯規"), "violation": ("違例", None)}[result]
        players = []
        for slot, action in zip(("PLAYER1", "PLAYER2"), actions):
            player_id = row[f"{slot}_ID"]
            if not action or player_id in ("", "0"):
                continue
            key = roles.get(player_id)
            players.append({"player_id": player_id, "name": names.get(player_id) or row[f"{slot}_NAME"], "action": action,
                            "team": "offense" if team_id(row[f"{slot}_TEAM_ID"]) == candidate["offense_team_id"] else "defense",
                            "role_key": key, "role": ROLE_NAMES.get(key) if key else None})
        shot = shot_kind(description) if result in ("made", "missed") else None
        points = (3 if "3PT" in description else 2) if result == "made" else None
        at = clip_time_s(clip, second)
        lead = players[0]["name"] if players else "球隊"
        summary = f"{lead} {shot}{label}" if shot else f"{lead} {label}"
        if result == "made" and len(players) > 1:
            summary += f"（{players[1]['name']} 助攻）"
        if result == "foul" and len(players) > 1:
            summary = f"{players[1]['name']} 造成犯規（{lead} 犯規）"
        return {"result": result, "label": label, "summary": summary, "description": description, "shot": shot, "points": points,
                "event_num": int(row["EVENTNUM"]), "period": period, "clock": row["PCTIMESTRING"], "clip_s": at,
                # Clock strings are whole seconds; a row in the same second as the last step reads as 0.
                "after_last_step_s": None if at is None else max(0.0, round(at - last_s, 1)),
                "team": players[0]["team"] if players else None, "players": players}
    return None


def clip_outcomes(clip, named, rows, pbp_sha256):
    candidates = []
    for candidate in named["candidates"]:
        last = clip["frames"][candidate["range"]["end_frame_index"]]
        candidates.append({"candidate_id": candidate["candidate_id"], "offense_team_id": candidate["offense_team_id"],
                           "last_step_s": round(last["t_ms"] / 1000, 1), "outcome": candidate_outcome(clip, candidate, rows)})
    return {"kind": "possession_outcomes", "schema_version": SCHEMA_VERSION, "clip_id": clip["clip_id"],
            "source": {"pbp_file": "2015-16_pbp.csv", "pbp_sha256": pbp_sha256, "match": "period_and_game_clock",
                       "clock_resolution_s": 1},
            "note": "NBA 逐球紀錄；依節次與比賽時鐘對應，時間精度約一秒。只記錄回合結果，不代表戰術造成這個結果。",
            "candidates": candidates}


def build(data_dir, pbp_path):
    root = Path(data_dir).resolve(strict=True)
    manifest_path = root / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    # Only the demo library is extended in place; research outputs stay as exported.
    if not manifest.get("demo_selection"):
        raise ValueError(f"{root} 不是 build_demo_library.mjs 建立的展示片段庫，未寫入。")
    digest = hashlib.sha256(Path(pbp_path).read_bytes()).hexdigest()
    entries = [e for e in manifest["clips"] if e.get("named_play_path")]
    games = load_pbp(pbp_path, {re.match(r"\d{10}", e["clip_id"])[0] for e in entries})
    (root / "outcomes").mkdir(exist_ok=True)
    written = []
    for entry in entries:
        clip = json.loads((root / entry["path"]).read_text(encoding="utf-8"))
        named = json.loads((root / entry["named_play_path"]).read_text(encoding="utf-8"))
        document = clip_outcomes(clip, named, games.get(clip["game"]["game_id"], []), digest)
        relative = f"outcomes/{entry['clip_id']}.json"
        (root / relative).write_text(json.dumps(document, ensure_ascii=False, indent=1), encoding="utf-8")
        entry["outcome_path"] = relative
        written.append(document)
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    return written


def main(argv=None):
    parser = argparse.ArgumentParser(description="Add play-by-play possession outcomes to the demo clip library.")
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--pbp", required=True, help="2015-16_pbp.csv")
    args = parser.parse_args(argv)
    for document in build(args.data_dir, args.pbp):
        for c in document["candidates"]:
            o = c["outcome"]
            print(document["clip_id"], c["candidate_id"][-8:], "—" if o is None else f'{o["clip_s"]}s {o["summary"]}（最後一步後 {o["after_last_step_s"]}s）')


if __name__ == "__main__":
    main()
