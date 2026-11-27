from flask import Flask, render_template, send_from_directory, jsonify
from flask_socketio import SocketIO, emit, join_room
import os, random, string, threading, time, secrets

app = Flask(__name__, template_folder='templates', static_folder='static')
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', secrets.token_hex(16))
socketio = SocketIO(app, cors_allowed_origins='*', async_mode='eventlet')

# Фішки: літери, кількість і бали наближені до української настільної версії.
TILES = {
    'А': (8,1), 'Б': (2,4), 'В': (4,2), 'Г': (4,2), 'Ґ': (1,12), 'Д': (4,3),
    'Е': (8,1), 'Є': (2,8), 'Ж': (2,6), 'З': (4,2), 'И': (5,1), 'І': (6,1),
    'Ї': (1,8), 'Й': (2,4), 'К': (5,2), 'Л': (4,2), 'М': (4,2), 'Н': (6,1),
    'О': (9,1), 'П': (4,2), 'Р': (4,2), 'С': (4,2), 'Т': (5,2), 'У': (4,2),
    'Ф': (1,12), 'Х': (1,10), 'Ц': (1,6), 'Ч': (1,6), 'Ш': (1,8), 'Щ': (1,10),
    'Ь': (2,4), 'Ю': (1,10), 'Я': (4,2), '*': (2,0)
}

rooms = {}
room_lock = threading.RLock()

PREMIUM = {
    (0,0): 'TW', (7,0): 'TW', (14,0): 'TW', (0,7): 'TW', (14,7): 'TW',
    (0,14): 'TW', (7,14): 'TW', (14,14): 'TW',
    (3,0): 'DL', (11,0): 'DL', (6,2): 'DL', (8,2): 'DL', (1,5): 'DL',
    (5,5): 'DL', (9,5): 'DL', (13,5): 'DL', (2,6): 'DL', (12,6): 'DL',
    (2,8): 'DL', (12,8): 'DL', (1,9): 'DL', (5,9): 'DL', (9,9): 'DL',
    (13,9): 'DL', (6,12): 'DL', (8,12): 'DL', (3,14): 'DL', (11,14): 'DL',
    (1,1): 'TL', (13,1): 'TL', (2,2): 'TL', (12,2): 'TL', (3,3): 'TL',
    (11,3): 'TL', (4,4): 'TL', (10,4): 'TL', (5,6): 'TL', (9,6): 'TL',
    (5,8): 'TL', (9,8): 'TL', (4,10): 'TL', (10,10): 'TL', (3,11): 'TL',
    (11,11): 'TL', (2,12): 'TL', (12,12): 'TL', (1,13): 'TL', (13,13): 'TL',
}
PREMIUM[(7,7)] = 'TW'

try:
    with open('dictionary/words_spell.txt', 'r', encoding='utf-8') as f:
        WORDS = frozenset(line.strip().upper().replace('’', "'") for line in f if line.strip())
except FileNotFoundError:
    WORDS = frozenset()


def new_bag():
    bag=[]
    for letter,(count,_pts) in TILES.items():
        bag.extend([letter]*count)
    random.shuffle(bag)
    return bag


def make_room(name='PUBLIC', players=2, timed=False, minutes=15):
    code=''.join(random.choices(string.ascii_uppercase+string.digits,k=6))
    while code in rooms:
        code=''.join(random.choices(string.ascii_uppercase+string.digits,k=6))
    return code, {
        'code':code,'name':name,'capacity':players,'timed':timed,'minutes':minutes,
        'players':[],'board':[[None]*15 for _ in range(15)],'bag':new_bag(),
        'turn':0,'started':False,'finished':False,'consecutive_passes':0,
        'history':[],'turn_counter':0,'last_move':None
    }


def public_room_state(room, player_index=None):
    return {
        'code':room['code'],'name':room['name'],'capacity':room['capacity'],
        'timed':room['timed'],'minutes':room['minutes'],'started':room['started'],
        'finished':room['finished'],'turn':room['turn'],'turn_counter':room['turn_counter'],
        'board':room['board'],'bag_count':len(room['bag']),'history':room['history'][-20:],
        'players':[{'name':p['name'],'score':p['score'],'rack_count':len(p['rack']), 'connected':p['connected']} for p in room['players']],
        'rack':room['players'][player_index]['rack'] if player_index is not None and player_index < len(room['players']) else []
    }


def broadcast(room):
    for i,p in enumerate(room['players']):
        socketio.emit('game_state', public_room_state(room,i), to=p['sid'])


def is_center(row,col): return row==7 and col==7


def extract_new_words(board, placed):
    """Знаходить нові горизонтальні/вертикальні слова з усіх клітинок ходу."""
    coords=set((r,c) for r,c,_ in placed)
    words=[]
    directions=[(0,1),(1,0)]
    seen=set()
    for dr,dc in directions:
        for r,c in coords:
            # знайти початок слова
            pr,pc=r-dr,c-dc
            while 0<=pr<15 and 0<=pc<15 and board[pr][pc] is not None:
                r,c=pr,pc
                pr,pc=r-dr,c-dc
            chars=[]; cr,cc=r,c
            while 0<=cr<15 and 0<=cc<15 and board[cr][cc] is not None:
                chars.append((cr,cc,board[cr][cc]))
                cr,cc=cr+dr,cc+dc
            if len(chars)>1:
                key=(dr,dc,chars[0][0],chars[0][1])
                if key not seen:
                    seen.add(key)
                    words.append(chars)
    return words


def score_word(board, word_tiles, placed_coords):
    total=0; word_multiplier=1
    for r,c,tile in word_tiles:
        letter=tile['letter']
        pts=TILES.get(letter,(1,0))[1] if letter!='*' else 0
        if (r,c) in placed_coords:
            bonus=PREMIUM.get((r,c))
            if bonus=='DL': pts*=2
            elif bonus=='TL': pts*=3
            elif bonus=='TW': word_multiplier*=2
            elif bonus=='TL': pts*=3
        total+=pts
    return total*word_multiplier


def validate_move(room, player_index, placements):
    if room['finished']: return False,'Гру завершено'
    if player_index != room['turn']: return False,'Зараз хід іншого гравця'
    if not placements: return False,'Не викладено жодної фішки'
    if len(placements)>7: return False,'Забагато фішок'

    board=room['board']
    temp=[[row[:] for row in board]]
    placed=[]
    coords=set()
    for p in placements:
        r,c=p['row'],p['col']; letter=p['letter'].upper()
        if not (0<=r<15 and 0<=c<15): return False,'Неприпустима клітинка'
        if temp[r][c] is not None: return False,'Клітинка зайнята'
        if letter not in TILES: return False,'Неприпустима фішка'
        coords.add((r,c)); placed.append((r,c,{'letter':letter}))
        temp[r][c]=placed[-1][2]

    rows={r for r,c,_ in placed}; cols={c for r,c,_ in placed}
    if len(rows)>1 and len(cols)>1: return False,'Фішки мають утворювати прямий рядок'

    if room['turn_counter']==0:
        if not any(is_center(r,c) for r,c in coords): return False,'Перше слово має проходити через центр'
    else:
        connected=False
        for r,c in coords:
            for dr,dc in ((1,0),(-1,0),(0,1),(0,-1)):
                nr,nc=r+dr,c+dc
                if 0<=nr<15 and 0<=nc<15 and board[nr][nc] is not None:
                    connected=True
        if not connected: return False,'Нове слово має з’єднуватися з попередніми'

    words=extract_new_words(temp,placed)
    if not words: return False,'Не утворено слово'

    for word in words:
        text=''.join('А' if x[2]['letter']=='*' else x[2]['letter'] for x in word)
        if len(text)<2:
            continue
        if WORDS and text not in WORDS:
            return False,f'Слово «{text}» відсутнє у словнику ВЕСУМ'

    total=0; details=[]
    for word in words:
        score=score_word(temp,word,coords)
        text=''.join(x[2]['letter'] for x in word)
        details.append({'word':text,'score':score})
        total+=score

    if len(placed)==7: total+=50
    return True,{'score':total,'details':details,'placed':placed,'board':temp}

@app.route('/')
def index(): return render_template('index.html')

@app.route('/health')
def health(): return jsonify({'ok':True,'dictionary_words':len(WORDS)})

@app.route('/license')
def license():
    return send_from_directory('.', 'LICENSE_DICT.txt')

@socketio.on('connect')
def on_connect(): emit('connected', {'sid':request.sid})

@socketio.on('disconnect')
def on_disconnect():
    with room_lock:
        for room in rooms.values():
            for p in room['players']:
                if p['sid']==request.sid:
                    p['connected']=False
        broadcast(room)

@socketio.on('create_room')
def create_room(data):
    code,room=make_room(data.get('name','PUBLIC'),int(data.get('players',2)),bool(data.get('timed')),int(data.get('minutes',15)))
    name=(data.get('player_name') or 'Гравець').strip()[:24]
    room['players'].append({'name':name,'score':0,'rack':[],'sid':request.sid,'token':secrets.token_urlsafe(12),'connected':True})
    room['players'][0]['rack']=room['bag'][:7]; del room['bag'][:7]
    with room_lock: rooms[code]=room
    join_room(code)
    emit('room_created',{'code':code,'token':room['players'][0]['token'],'player_index':0})
    emit('game_state',public_room_state(room,0))

@socketio.on('join_room')
def join_room_event(data):
    code=(data.get('code') or '').upper()
    with room_lock:
        room=rooms.get(code)
        if not room: return emit('error_message',{'message':'Кімнату не знайдено'})
        token=data.get('token')
        if token:
            for i,p in enumerate(room['players']):
                if p['token']==token:
                    p['sid']=request.sid;p['connected']=True
                    join_room(code); emit('game_state',public_room_state(room,i)); broadcast(room); return
        if room['started']: return emit('error_message',{'message':'Гра вже розпочалася'})
        if len(room['players'])>=room['capacity']: return emit('error_message',{'message':'Кімната повна'})
        name=(data.get('player_name') or f'Гравець {len(room['players'])+1}').strip()[:24]
        p={'name':name,'score':0,'rack':[],'sid':request.sid,'token':secrets.token_urlsafe(12),'connected':True}
        p['rack']=room['bag'][:7]; del room['bag'][:7]
        room['players'].append(p); i=len(room['players'])-1
        join_room(code)
        broadcast(room)

@socketio.on('start_game')
def start_game(data):
    code=data.get('code'); room=rooms.get(code)
    if not room: return
    if len(room['players'])!=room['capacity']: return emit('error_message',{'message':'Очікуємо інших гравців'})
    room['started']=True;room['turn_counter']=0
    broadcast(room)

@socketio.on('submit_move')
def submit_move(data):
    code=data.get('code'); room=rooms.get(code)
    if not room: return
    player=None
    for i,p in enumerate(room['players']):
        if p['sid']==request.sid: player=i
    if player is None: return
    placements=data.get('placements',[])
    ok,result=validate_move(room,player,placements)
    if not ok: return emit('error_message',{'message':result})
    rack=room['players'][player]['rack']
    for r,c,t in result['placed']:
        found=None
        for j,x in enumerate(rack):
            if x==t['letter']:
                found=j; break
        if found is None and '*' in rack:
            found=rack.index('*')
        if found is None:
            return emit('error_message',{'message':'Такої фішки немає на підставці'})
        rack.pop(found)
    room['board']=result['board']
    room['players'][player]['score']+=result['score']
    room['turn_counter']+=1
    room['consecutive_passes']=0
    take=min(len(placements),len(room['bag']))
    rack.extend(room['bag'][:take]); del room['bag'][:take]
    room['history'].append({'player':room['players'][player]['name'],'words':result['details'],'score':result['score']})
    room['turn']=(room['turn']+1)%room['capacity']
    broadcast(room)

@socketio.on('pass_move')
def pass_move(data):
    code=data.get('code'); room=rooms.get(code)
    if not room:return
    idx=next((i for i,p in enumerate(room['players']) if p['sid']==request.sid),None)
    if idx!=room['turn']: return emit('error_message',{'message':'Не ваш хід'})
    room['consecutive_passes']+=1
    room['history'].append({'player':room['players'][idx]['name'],'words':[{'word':'Пропуск','score':0}],'score':0})
    if room['consecutive_passes']>=len(room['players'])*2:
        room['finished']=True
    room['turn']=(room['turn']+1)%room['capacity']
    broadcast(room)

@socketio.on('exchange_tiles')
def exchange_tiles(data):
    code=data.get('code'); room=rooms.get(code)
    if not room:return
    idx=next((i for i,p in enumerate(room['players']) if p['sid']==request.sid),None)
    if idx!=room['turn']: return emit('error_message',{'message':'Не ваш хід'})
    letters=data.get('letters',[])[:7]
    rack=room['players'][idx]['rack']
    for letter in letters:
        if letter not in rack: return emit('error_message',{'message':'Фішки не на підставці'})
        rack.remove(letter)
    if len(room['bag'])<len(letters):
        rack.extend(letters)
        return emit('error_message',{'message':'Недостатньо фішок у мішку'})
    room['bag'].extend(letters);random.shuffle(room['bag'])
    rack.extend(room['bag'][:len(letters)]);del room['bag'][:len(letters)]
    room['consecutive_passes']=0
    room['turn']=(idx+1)%room['capacity']
    broadcast(room)

if __name__=='__main__':
    port=int(os.environ.get('PORT',5000));socketio.run(app,host='0.0.0.0',port=port,debug=False)
