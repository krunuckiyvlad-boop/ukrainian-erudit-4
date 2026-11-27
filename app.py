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

socketio = SocketIO(
    app,
    cors_allowed_origins=os.environ.get("CORS_ORIGINS", "*").split(","),
    async_mode="threading",
)

TILES = {
    "А": (8, 1), "Б": (2, 4), "В": (4, 2), "Г": (4, 2),
    "Ґ": (1, 10), "Д": (4, 2), "Е": (8, 1), "Є": (1, 8),
    "Ж": (1, 6), "З": (2, 3), "И": (5, 1), "І": (6, 1),
    "Ї": (1, 8), "Й": (1, 5), "К": (4, 2), "Л": (4, 2),
    "М": (4, 2), "Н": (6, 1), "О": (9, 1), "П": (4, 2),
    "Р": (4, 2), "С": (4, 2), "Т": (5, 1), "У": (4, 2),
    "Ф": (1, 8), "Х": (1, 5), "Ц": (1, 5), "Ч": (1, 5),
    "Ш": (1, 8), "Щ": (1, 10), "Ь": (2, 3),
    "Ю": (1, 8), "Я": (2, 3), "*": (2, 0),
}

PREMIUM = {}

for coordinate in (
    (0, 0), (0, 7), (0, 14),
    (7, 0), (7, 14),
    (14, 0), (14, 7), (14, 14),
):
    PREMIUM[coordinate] = "TW"

for coordinate in (
    (1, 1), (2, 2), (3, 3), (4, 4), (7, 7),
    (10, 10), (11, 11), (12, 12), (13, 13),
    (1, 13), (2, 12), (3, 11), (4, 10),
    (10, 4), (11, 3), (12, 2), (13, 1),
):
    PREMIUM[coordinate] = "DW"

for coordinate in (
    (0, 3), (0, 11), (2, 6), (2, 8), (3, 7),
    (6, 2), (6, 6), (6, 8), (6, 12),
    (7, 3), (7, 11), (8, 2), (8, 6),
    (8, 8), (8, 12), (11, 7),
    (12, 6), (12, 8), (14, 3), (14, 11),
):
    PREMIUM[coordinate] = "DL"

for coordinate in (
    (1, 5), (1, 9), (5, 1), (5, 5),
    (5, 9), (5, 13), (9, 1), (9, 5),
    (9, 9), (9, 13), (13, 5), (13, 9),
):
    PREMIUM[coordinate] = "TL"

DICTIONARY_PATH = ROOT / "dictionary" / "words_spell.txt"

try:
    with DICTIONARY_PATH.open("r", encoding="utf-8") as dictionary_file:
        WORDS = frozenset(
            line.strip().upper().replace("’", "'")
            for line in dictionary_file
            if line.strip()
        )
except FileNotFoundError:
    WORDS = frozenset()

rooms: dict[str, dict] = {}
room_lock = threading.RLock()


def new_bag() -> list[str]:
    bag = [
        letter
        for letter, (count, _) in TILES.items()
        for _ in range(count)
    ]
    random.shuffle(bag)
    return bag


def make_room(data: dict) -> tuple[str, dict]:
    capacity = int(data.get("players", 2))
    if capacity not in (2, 4):
        raise ValueError("Грати можна удвох або вчотирьох")

    timed = bool(data.get("timed"))
    minutes = max(1, min(60, int(data.get("minutes", 15))))

    code = "".join(
        random.choices(string.ascii_uppercase + string.digits, k=6)
    )
    while code in rooms:
        code = "".join(
            random.choices(string.ascii_uppercase + string.digits, k=6)
        )

    room = {
        "code": code,
        "name": str(data.get("name", "Гра"))[:30],
        "capacity": capacity,
        "timed": timed,
        "minutes": minutes,
        "players": [],
        "board": [[None] * 15 for _ in range(15)],
        "bag": new_bag(),
        "turn": 0,
        "started": False,
        "finished": False,
        "consecutive_passes": 0,
        "history": [],
        "turn_counter": 0,
        "deadline": None,
    }
    return code, room


def state_for(room: dict, player_index: int | None = None) -> dict:
    seconds_left = None
    if room["timed"] and room["deadline"]:
        seconds_left = max(0, int(room["deadline"] - time.time()))

    rack = []
    if (
        player_index is not None
        and player_index < len(room["players"])
    ):
        rack = room["players"][player_index]["rack"]

    return {
        "code": room["code"],
        "name": room["name"],
        "capacity": room["capacity"],
        "timed": room["timed"],
        "minutes": room["minutes"],
        "started": room["started"],
        "finished": room["finished"],
        "turn": room["turn"],
        "turn_counter": room["turn_counter"],
        "seconds_left": seconds_left,
        "board": room["board"],
        "bag_count": len(room["bag"]),
        "dictionary_ready": bool(WORDS),
        "dictionary_words": len(WORDS),
        "history": room["history"][-30:],
        "players": [
            {
                "name": player["name"],
                "score": player["score"],
                "rack_count": len(player["rack"]),
                "connected": player["connected"],
            }
            for player in room["players"]
        ],
        "rack": rack,
    }


def broadcast(room: dict) -> None:
    for index, player in enumerate(room["players"]):
        socketio.emit(
            "game_state",
            state_for(room, index),
            to=player["sid"],
        )


def find_words(
    board: list[list],
    new_coordinates: set[tuple[int, int]],
) -> list[list[tuple[int, int, dict]]]:
    found = {}

    for row, column in new_coordinates:
        for delta_row, delta_column in ((0, 1), (1, 0)):
            start_row, start_column = row, column

            while (
                0 <= start_row - delta_row < 15
                and 0 <= start_column - delta_column < 15
                and board[start_row - delta_row][start_column - delta_column]
            ):
                start_row -= delta_row
                start_column -= delta_column

            cells = []
            current_row = start_row
            current_column = start_column

            while (
                0 <= current_row < 15
                and 0 <= current_column < 15
                and board[current_row][current_column]
            ):
                cells.append(
                    (
                        current_row,
                        current_column,
                        board[current_row][current_column],
                    )
                )
                current_row += delta_row
                current_column += delta_column

            if len(cells) > 1:
                found[
                    (delta_row, delta_column, start_row, start_column)
                ] = cells

    return list(found.values())


def score_word(cells: list, new_coordinates: set) -> int:
    subtotal = 0
    word_multiplier = 1

    for row, column, tile in cells:
        if tile.get("blank"):
            points = 0
        else:
            points = TILES[tile["letter"]][1]

        if (row, column) in new_coordinates:
            bonus = PREMIUM.get((row, column))
            if bonus == "DL":
                points *= 2
            elif bonus == "TL":
                points *= 3
            elif bonus == "DW":
                word_multiplier *= 2
            elif bonus == "TW":
                word_multiplier *= 3

        subtotal += points

    return subtotal * word_multiplier


def validate_move(
    room: dict,
    player_index: int,
    placements: list,
) -> tuple[bool, str | dict]:
    if not room["started"]:
        return False, "Гра ще не розпочалася"
    if room["finished"]:
        return False, "Гру завершено"
    if player_index != room["turn"]:
        return False, "Зараз хід іншого гравця"
    if not WORDS:
        return False, "Словник ВЕСУМ не підготовлено"

    if not isinstance(placements, list):
        return False, "Некоректний формат ходу"
    if not 1 <= len(placements) <= 7:
        return False, "Викладіть від 1 до 7 фішок"

    board = [row[:] for row in room["board"]]
    rack = Counter(room["players"][player_index]["rack"])
    used = Counter()
    new_coordinates = set()

    for placement in placements:
        try:
            row = int(placement["row"])
            column = int(placement["col"])
            letter = str(placement["letter"]).upper()
        except (KeyError, TypeError, ValueError):
            return False, "Некоректна координата фішки"

        blank = bool(placement.get("blank", False))

        if not (0 <= row < 15 and 0 <= column < 15):
            return False, "Клітинка поза межами поля"
        if board[row][column] is not None:
            return False, "Клітинка вже зайнята"
        if letter not in TILES or letter == "*":
            return False, "Неприпустима фішка"

        used["*" if blank else letter] += 1
        board[row][column] = {
            "letter": letter,
            "blank": blank,
        }
        new_coordinates.add((row, column))

    if any(used[letter] > rack[letter] for letter in used):
        return False, "Потрібні фішки відсутні на підставці"

    rows = {row for row, _ in new_coordinates}
    columns = {column for _, column in new_coordinates}

    if len(rows) > 1 and len(columns) > 1:
        return False, "Фішки мають утворювати один рядок"

    if room["turn_counter"] == 0:
        if (7, 7) not in new_coordinates:
            return False, "Перше слово має проходити через центр"
    else:
        connected = False
        for row, column in new_coordinates:
            for delta_row, delta_column in (
                (-1, 0), (1, 0), (0, -1), (0, 1),
            ):
                neighbor_row = row + delta_row
                neighbor_column = column + delta_column
                if (
                    0 <= neighbor_row < 15
                    and 0 <= neighbor_column < 15
                    and room["board"][neighbor_row][neighbor_column]
                ):
                    connected = True
                    break

        if not connected:
            return False, "Нове слово має з’єднуватися з попередніми"

    if len(new_coordinates) > 1:
        horizontal = len(rows) == 1
        fixed = next(iter(rows if horizontal else columns))
        positions = sorted(
            column if horizontal else row
            for row, column in new_coordinates
        )

        for position in range(positions[0], positions[-1] + 1):
            row = fixed if horizontal else position
            column = position if horizontal else fixed
            if board[row][column] is None:
                return False, "Між фішками не може бути порожніх клітинок"

    words = find_words(board, new_coordinates)
    if not words:
        return False, "Хід не утворює слова"

    details = []
    total_score = 0

    for cells in words:
        word = "".join(tile["letter"] for _, _, tile in cells)
        normalized_word = word.upper().replace("’", "'")

        if normalized_word not in WORDS:
            return False, f"Слово «{word}» відсутнє у словнику ВЕСУМ"

        score = score_word(cells, new_coordinates)
        details.append({"word": word, "score": score})
        total_score += score

    if len(new_coordinates) == 7:
        total_score += 50

    return True, {
        "board": board,
        "used": used,
        "details": details,
        "score": total_score,
    }


def next_turn(room: dict) -> None:
    room["turn"] = (room["turn"] + 1) % len(room["players"])
    if room["timed"] and room["started"] and not room["finished"]:
        room["deadline"] = time.time() + room["minutes"] * 60
    else:
        room["deadline"] = None


@app.route("/")
def index():
    return render_template("index.html")


@app.get("/health")
def health():
    return jsonify(
        ok=True,
        dictionary_ready=bool(WORDS),
        dictionary_words=len(WORDS),
    )


@socketio.on("connect")
def on_connect():
    emit("connected", {"sid": request.sid})


@socketio.on("disconnect")
def on_disconnect():
    with room_lock:
        for room in rooms.values():
            changed = False
            for player in room["players"]:
                if player["sid"] == request.sid:
                    player["connected"] = False
                    changed = True
            if changed:
                broadcast(room)


@socketio.on("create_room")
def create_room(data):
    data = data or {}

    try:
        code, room = make_room(data)
    except (TypeError, ValueError) as error:
        return emit("error_message", {"message": str(error)})

    name = str(data.get("player_name") or "Гравець").strip()[:24]
    player = {
        "name": name,
        "score": 0,
        "rack": [],
        "sid": request.sid,
        "token": secrets.token_urlsafe(24),
        "connected": True,
    }

    player["rack"] = room["bag"][:7]
    room["bag"] = room["bag"][7:]
    room["players"].append(player)

    with room_lock:
        rooms[code] = room

    join_room(code)
    emit(
        "room_created",
        {
            "code": code,
            "token": player["token"],
            "player_index": 0,
        },
    )
    emit("game_state", state_for(room, 0))


@socketio.on("join_room")
def join_room_event(data):
    data = data or {}
    code = str(data.get("code", "")).upper()

    with room_lock:
        room = rooms.get(code)
        if not room:
            return emit(
                "error_message",
                {"message": "Кімнату не знайдено"},
            )

        supplied_token = data.get("token")
        if supplied_token:
            for index, player in enumerate(room["players"]):
                if secrets.compare_digest(
                    str(supplied_token),
                    player["token"],
                ):
                    player["sid"] = request.sid
                    player["connected"] = True
                    join_room(code)
                    emit(
                        "room_joined",
                        {
                            "code": code,
                            "token": player["token"],
                            "player_index": index,
                        },
                    )
                    broadcast(room)
                    return

        if room["started"]:
            return emit(
                "error_message",
                {"message": "Гра вже розпочалася"},
            )
        if len(room["players"]) >= room["capacity"]:
            return emit(
                "error_message",
                {"message": "Кімната повна"},
            )

        name = str(
            data.get("player_name")
            or f"Гравець {len(room['players']) + 1}"
        ).strip()[:24]

        player = {
            "name": name,
            "score": 0,
            "rack": [],
            "sid": request.sid,
            "token": secrets.token_urlsafe(24),
            "connected": True,
        }

        player["rack"] = room["bag"][:7]
        room["bag"] = room["bag"][7:]
        room["players"].append(player)

        join_room(code)
        emit(
            "room_joined",
            {
                "code": code,
                "token": player["token"],
                "player_index": len(room["players"]) - 1,
            },
        )
        broadcast(room)


@socketio.on("start_game")
def start_game(data):
    data = data or {}
    code = data.get("code")

    with room_lock:
        room = rooms.get(code)
        if not room:
            return

        if room["players"][0]["sid"] != request.sid:
            return emit(
                "error_message",
                {"message": "Лише творець може почати гру"},
            )
        if len(room["players"]) != room["capacity"]:
            return emit(
                "error_message",
                {"message": "Очікуємо всіх гравців"},
            )
        if not WORDS:
            return emit(
                "error_message",
                {"message": "Словник ВЕСУМ не підготовлено"},
            )

        room["started"] = True
        room["deadline"] = (
            time.time() + room["minutes"] * 60
            if room["timed"]
            else None
        )
        broadcast(room)


@socketio.on("submit_move")
def submit_move(data):
    data = data or {}

    with room_lock:
        room = rooms.get(data.get("code"))
        if not room:
            return emit(
                "error_message",
                {"message": "Кімнату не знайдено"},
            )

        player_index = next(
            (
                index
                for index, player in enumerate(room["players"])
                if player["sid"] == request.sid
            ),
            None,
        )
        if player_index is None:
            return emit(
                "error_message",
                {"message": "Гравця не знайдено"},
            )

        valid, result = validate_move(
            room,
            player_index,
            data.get("placements", []),
        )
        if not valid:
            return emit("error_message", {"message": result})

        player = room["players"][player_index]

        for letter, amount in result["used"].items():
            for _ in range(amount):
                player["rack"].remove(letter)

        room["board"] = result["board"]
        player["score"] += result["score"]
        room["turn_counter"] += 1
        room["consecutive_passes"] = 0

        amount = min(7 - len(player["rack"]), len(room["bag"]))
        player["rack"].extend(room["bag"][:amount])
        room["bag"] = room["bag"][amount:]

        room["history"].append(
            {
                "player": player["name"],
                "words": result["details"],
                "score": result["score"],
            }
        )

        if not room["bag"] and not player["rack"]:
            room["finished"] = True
        else:
            next_turn(room)

        broadcast(room)


@socketio.on("pass_move")
def pass_move(data):
    data = data or {}

    with room_lock:
        room = rooms.get(data.get("code"))
        if not room:
            return

        player_index = next(
            (
                index
                for index, player in enumerate(room["players"])
                if player["sid"] == request.sid
            ),
            None,
        )

        if (
            player_index is None
            or not room["started"]
            or room["finished"]
            or player_index != room["turn"]
        ):
            return emit(
                "error_message",
                {"message": "Зараз не ваш хід"},
            )

        room["consecutive_passes"] += 1
        room["history"].append(
            {
                "player": room["players"][player_index]["name"],
                "words": [{"word": "Пропуск", "score": 0}],
                "score": 0,
            }
        )

        if room["consecutive_passes"] >= len(room["players"]) * 2:
            room["finished"] = True
        else:
            next_turn(room)

        broadcast(room)


@socketio.on("exchange_tiles")
def exchange_tiles(data):
    data = data or {}

    with room_lock:
        room = rooms.get(data.get("code"))
        if not room:
            return

        player_index = next(
            (
                index
                for index, player in enumerate(room["players"])
                if player["sid"] == request.sid
            ),
            None,
        )
        letters = data.get("letters", [])

        if (
            player_index is None
            or not room["started"]
            or room["finished"]
            or player_index != room["turn"]
        ):
            return emit(
                "error_message",
                {"message": "Зараз не ваш хід"},
            )

        if not isinstance(letters, list) or not letters or len(letters) > 7:
            return emit(
                "error_message",
                {"message": "Оберіть від 1 до 7 фішок"},
            )
        if len(room["bag"]) < len(letters):
            return emit(
                "error_message",
                {"message": "У мішку недостатньо фішок"},
            )

        rack = room["players"][player_index]["rack"]
        requested = Counter(letters)
        available = Counter(rack)

        if any(requested[letter] > available[letter] for letter in requested):
            return emit(
                "error_message",
                {"message": "Обраних фішок немає на підставці"},
            )

        for letter in letters:
            rack.remove(letter)

        replacements = room["bag"][:len(letters)]
        room["bag"] = room["bag"][len(letters):]

        room["bag"].extend(letters)
        random.shuffle(room["bag"])
        rack.extend(replacements)

        room["consecutive_passes"] = 0
        next_turn(room)
        broadcast(room)


def timer_loop():
    while True:
        time.sleep(1)

        with room_lock:
            now = time.time()

            for room in rooms.values():
                if (
                    room["started"]
                    and not room["finished"]
                    and room["timed"]
                    and room["deadline"]
                    and now >= room["deadline"]
                ):
                    player_index = room["turn"]
                    player = room["players"][player_index]

                    room["history"].append(
                        {
                            "player": player["name"],
                            "words": [{"word": "Час вичерпано", "score": 0}],
                            "score": 0,
                        }
                    )
                    room["consecutive_passes"] += 1

                    if room["consecutive_passes"] >= len(room["players"]) * 2:
                        room["finished"] = True
                    else:
                        next_turn(room)

                    broadcast(room)

                elif (
                    room["started"]
                    and room["timed"]
                    and not room["finished"]
                ):
                    broadcast(room)


socketio.start_background_task(timer_loop)


if __name__ == "__main__":
    socketio.run(
        app,
        host="0.0.0.0",
        port=int(os.environ.get("PORT", 5000)),
    )
