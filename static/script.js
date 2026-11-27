const socket=io();
let roomCode=null,playerToken=null,playerIndex=null,game=null,selectedRack=[],pending={},dragTile=null;
const $=s=>document.querySelector(s);
const boardEl=$('#board'),rackEl=$('#rack');

socket.on('connect',()=>{$('#connectionBadge').textContent='● Онлайн';$('#connectionBadge').style.background='#1f7a51'});
socket.on('disconnect',()=>{$('#connectionBadge').textContent='● Переєднання';$('#connectionBadge').style.background='#9b5b35'});
socket.on('room_created',d=>{roomCode=d.code;playerToken=d.token;playerIndex=d.player_index;showGame();history.replaceState(null,'','?room='+roomCode)});
socket.on('game_state',state=>{game=state;roomCode=state.code;render(state)});
socket.on('error_message',d=>toast(d.message||'Сталася помилка')); 
socket.on('connected',()=>{});

$('#timerMode').onchange=e=>$('#timerWrap').style.display=e.target.value==='1'?'block':'none';
$('#createBtn').onclick=()=>socket.emit('create_room',{name:$('#roomName').value,player_name:$('#createName').value,players:+$('#playerCount').value,timed:$('#timerMode').value==='1',minutes:+$('#timerMinutes').value});
$('#joinBtn').onclick=()=>joinRoom($('#roomCode').value.toUpper(),$('#joinName').value);
$('#roomCode').onkeydown=e=>{if(e.key==='Enter')joinRoom(e.target.value.toUpperCase(),$('#joinName').value)};
$('#startBtn').onclick=()=>socket.emit('start_game',{code:roomCode});
$('#submitBtn').onclick=submitMove;
$('#passBtn').onclick=()=>socket.emit('pass_move',{code:roomCode});
$('#returnBtn').onclick=returnPending;
$('#exchangeBtn').onclick=exchangeTiles;
$('#copyInvite').onclick=async()=>{const link=location.origin+'/?room='+roomCode;await navigator.clipboard.writeText(link);toast('Посилання скопійовано')};

function joinRoom(code,name){if(!code)return toast('Введіть код кімнати');socket.emit('join_room',{code,name: name||'Гравець',token:playerToken,player_name:name})}
function showGame(){ $('#lobby').classList.add('hidden');$('#game').classList.remove('hidden') }

function render(state){
  showGame();$('#roomCodeView').textContent=state.code;$('#bagCount').textContent=state.bag_count;
  $('#startBtn').classList.toggle('hidden',state.started||state.capacity!==state.players.length||playerIndex!==0);
  const players=$('#playersList');players.innerHTML='';
  state.players.forEach((p,i)=>{const el=document.createElement('div');el.className='player'+(state.started&&i===state.turn?' active':'');el.innerHTML=`<div class="player-name"><span class="avatar">${i+1}</span><span>${escapeHtml(p.name)}${p.connected?'':' · офлайн'}</span></div><b>${p.score}</b>`;players.appendChild(el)});
  if(!state.started)$('#turnIndicator').textContent=`Очікується ${state.capacity-state.players.length} гравців`;
  else if(state.finished)$('#turnIndicator').textContent='Гру завершено';
  else $('#turnIndicator').textContent=state.players[state.turn]?.name+' — хід';
  renderBoard(state.board);renderRack(state.rack);
  const details=$('#moveDetails');
  if(state.history.length){const m=state.history[state.history.length-1];details.innerHTML=`<strong>${escapeHtml(m.player)}</strong><br>Бали: <b>+${m.score}</b><br>`+m.words.map(x=>`<div>${escapeHtml(x.word)} — ${x.score}</div>`).join('')}else details.innerHTML='<p>Ще немає ходів.</p>';
}

function renderBoard(board){
  boardEl.innerHTML='';
  for(let r=0;r<15;r++)for(let c=0;c<15;c++){
    const cell=document.createElement('div');cell.className='cell';cell.dataset.row=r;cell.dataset.col=c;
    const bonus=getBonus(r,c);if(bonus)cell.classList.add(bonus);
    if(r===7&&c===7&&board[r][c]===null)cell.classList.add('CENTER');
    if(board[r][c]){
      const t=document.createElement('div');t.className='tile placed';t.innerHTML=`${board[r][c].letter}${board[r][c].letter==='*'?'<small>0</small>':''}`;cell.appendChild(t);
    }
    cell.ondragover=e=>{e.preventDefault();cell.classList.add('drop-hover')};cell.ondragleave=()=>cell.classList.remove('drop-hover');
    cell.ondrop=e=>{e.preventChange;placePending(dragTile,r,c,cell)};
    cell.onclick=()=>{if(pending[`${r},${c}`])returnPendingTile(r,c)};
    cell.ondblclick=()=>{if(pending[`${r},${c}`])returnPendingTile(r,c)};
    cell.addEventListener('touchend',e=>{if(window.touchDrag&&window.touchDrag.active)placePending(window.touchDrag.tile,+cell.dataset.row,+cell.dataset.col,cell)});
    boardEl.appendChild(cell)
  }
}

function getBonus(r,c){const DL=[[3,0],[11,0],[6,2],[8,2],[1,5],[5,5],[9,5],[13,5],[2,6],[12,6],[2,8],[12,8],[1,9],[5,9],[9,9],[13,9],[6,12],[8,12],[3,14],[11,14]].some(x=>x[0]==r&&x[1]==c);const TW=[[0,0],[7,0],[14,0],[0,7],[14,7],[0,14],[7,14],[14,14],[7,7]].some(x=>x[0]==r&&x[1]==c);const TL=[[1,1],[13,1],[2,2],[12,2],[3,3],[11,3],[4,4],[10,4],[5,6],[9,6],[5,8],[9,8],[4,10],[10,10],[3,11],[11,11],[2,12],[12,12],[1,13],[13,13]].some(x=>x[0]==r&&x[1]==c);if(TW)return'DW';if(TL)return'TL';if(DL)return'DL';}

function renderRack(rack){rackEl.innerHTML='';rack.forEach((letter,i)=>{const tile=document.createElement('div');tile.className='tile';tile.draggable=true;tile.dataset.letter=letter;tile.innerHTML=`${letter}<small>${tilePoints(letter)}</small>`;tile.ondragstart=()=>dragTile={letter,index:i};tile.onclick=()=>selectRackTile(tile,i,letter);tile.addEventListener('touchstart',e=>{e.preventDefault();window.touchDrag={active:true,tile:{letter,index:i}}},{passive:false});tile.addEventListener('touchmove',e=>{e.preventDefault();const el=document.elementFromPoint(e.touches[0].clientX,e.touches[0].clientY);document.querySelectorAll('.drop-hover').forEach(x=>x.classList.remove('drop-hover'));if(el?.classList.contains('cell'))el.classList.add('drop-hover')},{passive:false});tile.addEventListener('touchend',()=>{setTimeout(()=>window.touchDrag=null,50)});rackEl.appendChild(tile)});
}
function tilePoints(l){const pts={А:1,Б:4,В:2,Г:2,Ґ:12,Д:3,Е:1,Є:8,Ж:6,З:2,И:1,І:1,Ї:8,Й:4,К:2,Л:2,М:2,Н:1,О:1,П:2,Р:2,С:2,Т:2,У:2,Ф:12,Х:10,Ц:6,Ч:6,Ш:8,Щ:10,Ь:4,Ю:10,Я:2,'*':0};return pts[l]||0}
function selectRackTile(tile,i,letter){tile.classList.toggle('selected');selectedRack=tile.classList.contains('selected')?[...selectedRack,i]:selectedRack.filter(x=>x!==i)}
function placePending(drag,r,c,cell){if(!drag)return;if(!game||game.finished)return;if(game.board[r][c])return;if(pending[`${r},${c}`])return;let letter=drag.letter;if(letter==='*'){letter=prompt('Якою літерою замінити *?','А')?.trim().toUpperCase().slice(0,1);if(!letter)return}pending[`${r},${c}`]={letter,source:drag};const tile=document.createElement('div');tile.className='tile placed';tile.innerHTML=`${letter}<small>${tilePoints(letter)}</small>`;cell.appendChild(tile);const rackTiles=[...rackEl.children];if(rackTiles[drag.index])rackTiles[drag.index].style.visibility='hidden'}
function returnPendingTile(r,c){const p=pending[`${r},${c}`];if(!p)return;delete pending[`${r},${c}`];const rackTiles=[...rackEl.children];if(rackTiles[p.source.index])rackTiles[p.source.index].style.visibility='visible';renderBoard(game.board)}
function returnPending(){pending={};renderBoard(game.board);renderRack(game.rack)}
function submitMove(){const placements=Object.entries(pending).map(([key,p])=>{const [row,col]=key.split(',').map(Number);return{row,col,letter:p.letter}});socket.emit('submit_move',{code:roomCode,placements});pending={}}
function exchangeTiles(){if(!game)return;const rack=game.rack;if(!rack.length)return toast('Підставка порожня');const letters=prompt('Введіть літери для обміну через пробіл','').toUpperCase().split(/\s+/).filter(Boolean);if(letters.length)socket.emit('exchange_tiles',{code:roomCode,letters})}
function toast(message){const el=$('#toast');el.textContent=message;el.classList.add('show');clearTimeout(el.t);el.t=setTimeout(()=>el.classList.remove('show'),3000)}
function escapeHtml(s){return String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":"&#039;"}[c]))}

const url=new URL(location.href);const invited=url.searchParams.get('room');if(invited){$('#roomCode').value=invited.toUpperCase()}
