"""Server-authoritative Ukrainian Erudite game. Dictionary data are generated from VESUM."""
from __future__ import annotations

import os
import random
import secrets
import string
import threading
import time
from collections import Counter
from pathlib import Path

from flask import Flask, jsonify, render_template, request
from flask_socketio import SocketIO, emit, join_room

ROOT = Path(__file__).resolve().parent
app = Flask(__name__, template_folder="templates", static_folder="static")
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", secrets.token_hex(32))
socketio = SocketIO(app, cors_allowed_origins=os.environ.get("CORS_ORIGINS", "*").split(","), async_mode="threading")

# Letter counts and values for a 100-tile Ukrainian set (including two blanks).
TILES = {
    "А": (8, 1), "Б": (2, 4), "В": (4, 2), "Г": (4, 2), "Ґ": (1, 10), "Д": (4, 2),
    "Е": (8, 1), "Є": (1, 8), "Ж": (1, 6), "З": (2, 3), "И": (5, 1), "І": (6, 1),
    "Ї": (1, 8), "Й": (1, 5), "К": (4, 2), "Л": (4, 2), "М": (4, 2), "Н": (6, 1),
    "О": (9, 1), "П": (4, 2), "Р": (4, 2), "С": (4, 2), "Т": (5, 1), "У": (4, 2),
    "Ф": (1, 8), "Х": (1, 5), "Ц": (1, 5), "Ч": (1, 5), "Ш": (1, 8), "Щ": (1, 10),
    "Ь": (2, 3), "Ю": (1, 8), "Я": (2, 3), "*": (2, 0),
}
PREMIUM = {}
for rc in [(0, 0), (0, 7), (0, 14), (7, 0), (7, 14), (14, 0), (14, 7), (14, 14)]: PREMIUM[rc] = "TW"
for rc in [(1, 1), (2, 2), (3, 3), (4, 4), (7, 7), (10, 10), (11, 11), (12, 12), (13, 13), (1, 13), (2, 12), (3, 11), (4, 10), (10, 4), (11, 3), (12, 2), (13, 1)]: PREMIUM[rc] = "DW"
for rc in [(0, 3), (0, 11), (2, 6), (2, 8), (3, 7), (6, 2), (6, 6), (6, 8), (6, 12), (7, 3), (7, 11), (8, 2), (8, 6), (8, 8), (8, 12), (11, 7), (12, 6), (12, 8), (14, 3), (14, 11)]: PREMIUM[rc] = "DL"
for rc in [(1, 5), (1, 9), (5, 1), (5, 5), (5, 9), (5, 13), (9, 1), (9, 5), (9, 9), (9, 13), (13, 5), (13, 9)]: PREMIUM[rc] = "TL"

DICT_PATH = ROOT / "dictionary" / "words_spell.txt"
try:
    WORDS = frozenset(line.strip().upper().replace("’", "'") for line in DICT_PATH.open(encoding="utf-8") if line.strip())
except FileNotFoundError:
    WORDS = frozenset()

rooms: dict[str, dict] = {}
room_lock = threading.RLock()


def new_bag():
    bag = [letter for letter, (count, _) in TILES.items() for _ in range(count)]
    random.shuffle(bag)
    return bag


def make_room(data):
    capacity = int(data.get("players", 2))
    if capacity not in (2, 4):
        raise ValueError("Грати можна удвох або вчотирьох")
    timed = bool(data.get("timed"))
    minutes = max(1, min(60, int(data.get("minutes", 15))))
    code = "".join(random.choices(string.ascii_uppercase + string.digits, k=6))
    while code in rooms:
        code = "".join(random.choices(string.ascii_uppercase + string.digits, k=6))
    return code, {"code": code, "name": str(data.get("name", "Гра"))[:30], "capacity": capacity,
                  "timed": timed, "minutes": minutes, "players": [], "board": [[None] * 15 for _ in range(15)],
                  "bag": new_bag(), "turn": 0, "started": False, "finished": False,
                  "consecutive_passes": 0, "history": [], "turn_counter": 0, "deadline": None}


def state_for(room, player_index=None):
    return {"code": room["code"], "name": room["name"], "capacity": room["capacity"], "timed": room["timed"],
            "minutes": room["minutes"], "started": room["started"], "finished": room["finished"], "turn": room["turn"],
            "turn_counter": room["turn_counter"], "seconds_left": max(0, int(room["deadline"] - time.time())) if room["deadline"] else None,
            "board": room["board"], "bag_count": len(room["bag"]), "dictionary_ready": bool(WORDS),
            "history": room["history"][-30:],
            "players": [{"name": p["name"], "score": p["score"], "rack_count": len(p["rack"]), "connected": p["connected"]} for p in room["players"]],
            "rack": room["players"][player_index]["rack"] if player_index is not None and player_index < len(room["players"]) else []}


def broadcast(room):
    for i, player in enumerate(room["players"]):
        socketio.emit("game_state", state_for(room, i), to=player["sid"])


def find_words(board, new_coords):
    """Return each complete word containing a newly placed tile, exactly once."""
    found = {}
    for r, c in new_coords:
        for dr, dc in ((0, 1), (1, 0)):
            sr, sc = r, c
            while 0 <= sr - dr < 15 and 0 <= sc - dc < 15 and board[sr - dr][sc - dc]:
                sr, sc = sr - dr, sc - dc
            cells, rr, cc = [], sr, sc
            while 0 <= rr < 15 and 0 <= cc < 15 and board[rr][cc]:
                cells.append((rr, cc, board[rr][cc]))
                rr, cc = rr + dr, cc + dc
            if len(cells) > 1:
                found[(dr, dc, sr, sc)] = cells
    return list(found.values())


def score_word(cells, new_coords):
    subtotal, word_multiplier = 0, 1
    for r, c, tile in cells:
        points = 0 if tile.get("blank") else TILES[tile["letter"]][1]
        if (r, c) in new_coords:
            bonus = PREMIUM.get((r, c))
            if bonus == "DL": points *= 2
            elif bonus == "TL": points *= 3
            elif bonus == "DW": word_multiplier *= 2
            elif bonus == "TW": word_multiplier *= 3
        subtotal += points
    return subtotal * word_multiplier


def validate_move(room, player_index, placements):
    if not room["started"] or room["finished"]: return False, "Гра ще не почалася або вже завершена"
    if player_index != room["turn"]: return False, "Зараз хід іншого гравця"
    if not WORDS: return False, "Словник ВЕСУМ не підготовлено. Адміністратор має запустити prepare_dictionary.py"
    if not isinstance(placements, list) or not 1 <= len(placements) <= 7: return False, "Викладіть від 1 до 7 фішок"
    board = [row[:] for row in room["board"]]
    rack = Counter(room["players"][player_index]["rack"])
    new_coords, used = set(), Counter()
    for item in placements:
        try: r, c = int(item["row"]), int(item["col"])
        except (KeyError, TypeError, ValueError): return False, "Некоректна координата фішки"
        letter = str(item.get("letter", "")).upper()
        if not (0 <= r < 15 and 0 <= c < 15) or board[r][c] is not None: return False, "Клітинка поза полем або вже зайнята"
        if letter not in TILES or letter == "*": return False, "Для кожної фішки вкажіть українську літеру"
        blank = bool(item.get("blank"))
        used["*" if blank else letter] += 1
        board[r][c] = {"letter": letter, "blank": blank}
        new_coords.add((r, c))
    if any(used[k] > rack[k] for k in used): return False, "У вас немає потрібних фішок на підставці"

    rows, cols = {r for r, _ in new_coords}, {c for _, c in new_coords}
    if len(rows) > 1 and len(cols) > 1: return False, "Фішки одного ходу мають лежати в одному рядку або стовпці"
    if room["turn_counter"] == 0:
        if (7, 7) not in new_coords: return False, "Перше слово має проходити через центр"
    else:
        if not any(board[nr][nc] and (nr, nc) not in new_coords for r, c in new_coords
                   for nr, nc in ((r-1,c),(r+1,c),(r,c-1),(r,c+1)) if 0 <= nr < 15 and 0 <= nc < 15):
            return False, "Нове слово має з’єднуватися з наявними фішками"

    if len(new_coords) > 1:
        horizontal = len(rows) == 1
        axis = (0, 1) if horizontal else (1, 0)
        primary = sorted(c if horizontal else r for r, c in new_coords)
        fixed = next(iter(rows if horizontal else cols))
        lo, hi = primary[0], primary[-1]
        for pos in range(lo, hi + 1):
            r, c = (fixed, pos) if horizontal else (pos, fixed)
            if board[r][c] is None: return False, "Між фішками слова не може бути порожніх клітинок"

    words = find_words(board, new_coords)
    if not words: return False, "Хід не утворює слова щонайменше з двох літер"
    details, total = [], 0
    for cells in words:
        text = "".join(tile["letter"] for _, _, tile in cells)
        normalized = text.replace("’", "'").upper()
        if normalized not in WORDS: return False, f"Слово «{text}» відсутнє у словнику ВЕСУМ"
        points = score_word(cells, new_coords)
        details.append({"word": text, "score": points})
        total += points
    if len(new_coords) == 7: total += 50
    return True, {"board": board, "used": used, "details": details, "score": total}


def finish_if_empty(room, player_index):
    if not room["bag"] and not room["players"][player_index]["rack"]:
        for i, player in enumerate(room["players"]):
            deduction = sum(0 if x == "*" else TILES[x][1] for x in player["rack"])
            player["score"] -= deduction
            if i == player_index: player["score"] += sum(0 if x == "*" else TILES[x][1] for x in room["players"][i]["rack"])
        room["finished"] = True


def next_turn(room):
    room["turn"] = (room["turn"] + 1) % len(room["players"])
    room["deadline"] = time.time() + room["minutes"] * 60 if room["timed"] and room["started"] and not room["finished"] else None


@app.route("/")
def index(): return render_template("index.html")

@app.get("/health")
def health(): return jsonify(ok=True, dictionary_words=len(WORDS), dictionary_ready=bool(WORDS))

@app.get("/license")
def license_page(): return render_template("index.html")


@socketio.on("connect")
def on_connect(): emit("connected", {"sid": request.sid})


@socketio.on("disconnect")
def on_disconnect():
    with room_lock:
        for room in rooms.values():
            changed = False
            for player in room["players"]:
                if player["sid"] == request.sid:
                    player["connected"] = False
                    changed = True
            if changed: broadcast(room)


@socketio.on("create_room")
def create_room(data):
    try: code, room = make_room(data or {})
    except (ValueError, TypeError) as exc: return emit("error_message", {"message": str(exc)})
    name = str((data or {}).get("player_name") or "Гравець").strip()[:24]
    player = {"name": name, "score": 0, "rack": [], "sid": request.sid, "token": secrets.token_urlsafe(24), "connected": True}
    player["rack"], room["bag"] = room["bag"][:7], room["bag"][7:]
    room["players"].append(player)
    with room_lock: rooms[code] = room
    join_room(code)
    emit("room_created", {"code": code, "token": player["token"], "player_index": 0})
    emit("game_state", state_for(room, 0))


@socketio.on("join_room")
def join_room_event(data):
    data = data or {}; code = str(data.get("code", "")).upper()
    with room_lock:
        room = rooms.get(code)
        if not room: return emit("error_message", {"message": "Кімнату не знайдено"})
        for i, player in enumerate(room["players"]):
            if data.get("token") and secrets.compare_digest(str(data["token"]), player["token"]):
                player.update(sid=request.sid, connected=True)
                join_room(code); emit("room_joined", {"code": code, "token": player["token"], "player_index": i})
                broadcast(room); return
        if room["started"]: return emit("error_message", {"message": "Гра вже розпочалася"})
        if len(room["players"]) >= room["capacity"]: return emit("error_message", {"message": "Кімната повна"})
        player = {"name": str(data.get("player_name") or f"Гравець {len(room['players'])+1}").strip()[:24],
                  "score": 0, "rack": [], "sid": request.sid, "token": secrets.token_urlsafe(24), "connected": True}
        count = min(7, len(room["bag"])); player["rack"], room["bag"] = room["bag"][:count], room["bag"][count:]
        room["players"].append(player); join_room(code)
        emit("room_joined", {"code": code, "token": player["token"], "player_index": len(room["players"])-1})
        broadcast(room)


@socketio.on("start_game")
def start_game(data):
    with room_lock:
        room = rooms.get((data or {}).get("code"))
        if not room: return
        if room["players"][0]["sid"] != request.sid: return emit("error_message", {"message": "Лише творець кімнати може почати гру"})
        if len(room["players"]) != room["capacity"]: return emit("error_message", {"message": "Очікуємо всіх гравців"})
        if not WORDS: return emit("error_message", {"message": "Словник ВЕСУМ не підготовлено; гра не може перевіряти слова"})
        room["started"] = True
        room["deadline"] = time.time() + room["minutes"] * 60 if room["timed"] else None
        broadcast(room)


@socketio.on("submit_move")
def submit_move(data):
    data = data or {}
    with room_lock:
        room = rooms.get(data.get("code"))
        if not room: return emit("error_message", {"message": "Кімнату не знайдено"})
        idx = next((i for i, p in enumerate(room["players"]) if p["sid"] == request.sid), None)
        if idx is None: return emit("error_message", {"message": "Гравця не знайдено"})
        ok, result = validate_move(room, idx, data.get("placements"))
        if not ok: return emit("error_message", {"message": result})
        player = room["players"][idx]
        for letter, amount in result["used"].items():
            for _ in range(amount): player["rack"].remove(letter)
        room["board"] = result["board"]
        player["score"] += result["score"]
        room["turn_counter"] += 1; room["consecutive_passes"] = 0
        take = min(7 - len(player["rack"]), len(room["bag"]))
        player["rack"].extend(room["bag"][:take]); room["bag"] = room["bag"][take:]
        room["history"].append({"player": player["name"], "words": result["details"], "score": result["score"]})
        finish_if_empty(room, idx)
        if not room["finished"]: next_turn(room)
        broadcast(room)


@socketio.on("pass_move")
def pass_move(data):
    with room_lock:
        room = rooms.get((data or {}).get("code"))
        if not room: return
        idx = next((i for i,p in enumerate(room["players"]) if p["sid"] == request.sid), None)
        if idx is None or not room["started"] or room["finished"] or idx != room["turn"]: return emit("error_message", {"message": "Зараз не ваш хід"})
        room["consecutive_passes"] += 1
        room["history"].append({"player": room["players"][idx]["name"], "words": [{"word": "Пропуск", "score": 0}], "score": 0})
        if room["consecutive_passes"] >= len(room["players"]) * 2: room["finished"] = True
        if not room["finished"]: next_turn(room)
        broadcast(room)


@socketio.on("exchange_tiles")
def exchange_tiles(data):
    with room_lock:
        room = rooms.get((data or {}).get("code"))
        if not room: return
        idx = next((i for i,p in enumerate(room["players"]) if p["sid"] == request.sid), None)
        letters = (data or {}).get("letters", [])
        if idx is None or not room["started"] or room["finished"] or idx != room["turn"]: return emit("error_message", {"message": "Зараз не ваш хід"})
        if not isinstance(letters, list) or not letters or len(letters) > 7: return emit("error_message", {"message": "Оберіть фішки для обміну"})
        rack = room["players"][idx]["rack"]
        if len(room["bag"]) < len(letters): return emit("error_message", {"message": "У мішку недостатньо фішок для обміну"})
        if any(Counter(letters)[x] > Counter(rack)[x] for x in set(letters)): return emit("error_message", {"message": "Обраних фішок немає на підставці"})
        for letter in letters: rack.remove(letter)
        replacement = room["bag"][:len(letters)]; room["bag"] = room["bag"][len(letters):]
        room["bag"].extend(letters); random.shuffle(room["bag"]); rack.extend(replacement)
        room["consecutive_passes"] = 0; next_turn(room); broadcast(room)


def timer_loop():
    while True:
        time.sleep(1)
        with room_lock:
            now = time.time()
            for room in rooms.values():
                if room["started"] and not room["finished"] and room["deadline"] and now >= room["deadline"]:
                    player = room["players"][room["turn"]]
                    room["history"].append({"player": player["name"], "words": [{"word": "Час вичерпано", "score": 0}], "score": 0})
                    room["consecutive_passes"] += 1
                    if room["consecutive_passes"] >= len(room["players"]) * 2: room["finished"] = True
                    if not room["finished"]: next_turn(room)
                    broadcast(room)
                elif room["started"] and room["timed"] and not room["finished"]:
                    broadcast(room)


socketio.start_background_task(timer_loop)

if __name__ == "__main__":
    socketio.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), allow_unsafe_werkzeug=True)
