import {COMPARED, DAY, finite, percent, pp, dayTime, readIndex, orderEtfs, sameTicker, filterEtfs, fundFile, readFund, pointsFor, recorded, segments, rangeFor, historyCsv, listCsv} from './model.mjs';

const $ = id => document.getElementById(id);
const NS = 'http://www.w3.org/2000/svg';
const LIST_STEP = 100, TYPING_PAUSE = 250, NARROW = 640;
const colors = ['#3d9385','#7693b2','#ac9c7e','#8b92b7','#7faca9','#b88887','#93a779','#a598b0'];
const COUNTRIES = {KR:'한국', US:'미국'};
const STYLES = {Active:'액티브', Passive:'패시브'};
const GROUPS = ['이력 1년 이상 · 연환산 높은 순','이력 1년 미만 · 누적수익률 높은 순','가격을 확인하지 못한 ETF','기록이 끝난 ETF'];
const STATUSES = {market_close:'기준일 시세', latest_available:'과거 가용 시세', unavailable:'가격 없음', not_collected:'미수집'};
const state = {data:null, byId:new Map(), ordered:[], country:'all', kind:'all', query:'', eligibleOnly:false, sort:'return',
  selected:null, period:'all', start:'', end:'', focusScale:false, visible:[], listed:0, rowsToShow:30, loadId:0, loading:false, failed:false};
// ETF 한 개의 기록은 처음 볼 때 한 번만 받고, 새 데이터가 게시되면 다시 받습니다.
let loaded = new Map(), requests = new Map(), detailTimer = 0;
// 같은 그리기 코드로 두 차트를 그립니다. 누적수익률은 ETF 간 차이가 수백 배라서, 선택한 ETF가 있으면 항상 그 값에 축을 맞춥니다.
const CHARTS = [
  {key:'cagr', label:'연환산', svg:'chart', wrap:'chart-wrap', empty:'chart-empty', compare:'chart-compare', tip:'tooltip', clip:'plot-clip', cross:'crosshair', fitSelected:() => state.focusScale},
  {key:'cumulative', label:'누적', svg:'cum-chart', wrap:'cum-chart-wrap', empty:'cum-chart-empty', compare:'cum-chart-compare', tip:'cum-tooltip', clip:'cum-plot-clip', cross:'cum-crosshair', fitSelected:() => true},
];
const geometry = new Map();

function node(tag, attributes = {}, text = null) {
  const element = document.createElementNS(NS, tag);
  Object.entries(attributes).forEach(([key,value]) => element.setAttribute(key, String(value)));
  if (text !== null) element.textContent = text;
  return element;
}
function html(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined) element.textContent = text;
  return element;
}
const count = value => value.toLocaleString('ko-KR');
const rateClass = value => !finite(value) ? 'unavailable' : value < 0 ? 'negative' : 'positive';
const isYoung = point => finite(point?.cumulative) && !finite(point.cagr);
function seriesColor(id) {return colors[[...id].reduce((sum,c) => sum + c.charCodeAt(0),0) % colors.length];}
function showNotice(message, error = false) {
  $('notice').hidden = !message;
  $('notice').textContent = message;
  $('notice').classList.toggle('error',error);
}
function showStatus() {
  const {dates, etfs} = state.data, current = etfs.filter(row => row.current), today = current.filter(row => row.latest).length;
  if (!dates.length) showNotice('첫 수집을 기다리고 있습니다. 자동 수집이 완료되면 실제 데이터가 표시됩니다.');
  else if (dayTime(new Date().toLocaleDateString('sv-SE',{timeZone:'Asia/Seoul'})) - dayTime(dates.at(-1)) > 2 * DAY)
    showNotice(`마지막 저장일은 ${dates.at(-1)}입니다. GitHub Actions 실행 상태를 확인해 주세요.`);
  else if (today < current.length * .9)
    showNotice(`${dates.at(-1)}에는 ETF ${count(current.length)}개 중 ${count(today)}개만 저장했습니다. 나머지는 마지막으로 저장한 값과 날짜를 표시합니다.`);
  else if (dates.length === 1) showNotice('첫날의 실제 관측값입니다. 현재는 점 하나로 표시되며, 다음 날짜부터 기록이 쌓여 선으로 이어집니다.');
  else showNotice('');
}
async function getJSON(url, cache) {
  const response = await fetch(url, {cache});
  if (!response.ok) throw new Error(`데이터를 불러오지 못했습니다 (HTTP ${response.status}).`);
  return response.json();
}
function loadFund(row) {
  const {dates, updatedAt} = state.data, store = loaded, active = requests;
  if (!active.has(row.id)) {
    const url = `./data/history/${fundFile(row.id)}?v=${encodeURIComponent(updatedAt)}`;
    const read = async cache => store.set(row.id, readFund(await getJSON(url,cache),row,dates));
    // 게시 직후 이전 파일이 남아 있으면 목록과 날짜가 맞지 않으므로 한 번 더 새로 받습니다.
    active.set(row.id, read('default').catch(() => read('reload')).finally(() => active.delete(row.id)));
  }
  return active.get(row.id);
}
function drawnRows() {
  const rows = state.visible.slice(0,COMPARED), selected = state.byId.get(state.selected);
  return selected && !rows.includes(selected) ? [...rows,selected] : rows;
}
async function loadDetail() {
  clearTimeout(detailTimer);
  const id = ++state.loadId, rows = drawnRows(), missing = rows.filter(row => !loaded.has(row.id));
  state.loading = missing.length > 0;
  renderDetail(); // 이미 받은 기록은 기다리지 않고 바로 그립니다.
  if (!missing.length) {if (state.failed) {state.failed = false;showStatus();} return;}
  const results = await Promise.allSettled(missing.map(loadFund));
  if (id !== state.loadId) return;
  const lost = missing.filter((row,i) => results[i].status === 'rejected');
  state.loading = false;
  state.failed = lost.length === rows.length || lost.some(row => row.id === state.selected);
  if (state.failed) showNotice('수익률 기록을 불러오지 못했습니다. 잠시 후 새로고침해 주세요. 저장된 원본은 GitHub에서 확인할 수 있습니다.',true);
  else showStatus();
  renderDetail();
}
async function refresh() {
  $('refresh').disabled = true;
  try {
    const data = readIndex(await getJSON('./data/index.json','no-cache')), first = !state.data;
    if (first || state.failed || state.data.updatedAt !== data.updatedAt || String(state.data.dates) !== String(data.dates)) {
      Object.assign(state, {data, byId:new Map(data.etfs.map(row => [row.id,row])), ordered:orderEtfs(data.etfs,state.sort)});
      loaded = new Map();requests = new Map();
      if (state.period !== 'custom') [state.start,state.end] = rangeFor(data.dates,state.period);
      if (first) {
        const linked = new URLSearchParams(location.hash.slice(1)).get('etf');
        state.selected = state.byId.has(linked) ? linked : filterEtfs(state.ordered,state)[0]?.id ?? null;
      }
      renderOverview();
      applyFilters();
    }
    if (!state.failed) showStatus();
  } catch (error) {
    showNotice(error.message + ' 잠시 후 새로고침해 주세요.',true);
    if (!state.data) for (const chart of CHARTS) showMessage(chart,'수익률 데이터를 아직 불러오지 못했습니다.');
  } finally {$('refresh').disabled=false;}
}
function renderOverview() {
  const {dates, etfs, marketDates, updatedAt} = state.data, latest = dates.at(-1), current = etfs.filter(row => row.current);
  $('etf-count').textContent = count(current.length);
  $('universe-count').textContent = Object.entries(COUNTRIES).map(([key,name]) => `${name} ${count(current.filter(row => row.country === key).length)}개`).join(' · ')
    + (current.some(row => row.bond === 1) ? ' · 채권 ETF 포함' : '');
  $('day-count').textContent = count(dates.length) + '일';
  $('history-span').textContent = dates.length ? `${dates[0]} — ${latest}` : '수집을 시작하면 표시됩니다.';
  $('update-time').textContent = updatedAt ? new Date(updatedAt).toLocaleString('ko-KR',{timeZone:'Asia/Seoul',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false}) + ' KST 저장' : '첫 수집 대기 중';
  $('market-dates').textContent = `시장 기준일 · 한국 ${marketDates.KR ?? '—'} / 미국 ${marketDates.US ?? '—'}`;
  for (const id of ['start-date','end-date']) {$(id).min=dates[0] ?? '';$(id).max=latest ?? '';}
}
// 목록은 바로 바꾸고, 차트에 필요한 기록은 입력이 멈춘 뒤에 불러옵니다.
function applyFilters(pause = 0) {
  if (!state.data) return;
  state.visible = filterEtfs(state.ordered,state);
  if (state.selected && !state.visible.some(row => row.id === state.selected)) {state.selected=null;linkSelection();}
  document.querySelectorAll('[data-country]').forEach(button => button.setAttribute('aria-pressed',String(button.dataset.country===state.country)));
  document.querySelectorAll('[data-kind]').forEach(button => button.setAttribute('aria-pressed',String(button.dataset.kind===state.kind)));
  renderList();
  clearTimeout(detailTimer);
  if (pause) detailTimer = setTimeout(loadDetail,pause); else loadDetail();
}
const moreRows = html('button','list-more');
moreRows.type = 'button';
function listRow(row) {
  const button=html('button','etf-row');button.type='button';button.dataset.id=row.id;button.title=row.name;
  button.setAttribute('aria-pressed',String(row.id===state.selected));
  const line=html('span','ticker-line');line.append(html('span','ticker',row.ticker),html('span','country-tag',row.country));
  if (row.bond === 1) line.append(html('span','bond-tag','채권'));
  if (row.current && !row.latest) line.append(html('span','country-tag',`${row.observed.slice(5).replace('-','.')} 기록`));
  const rate=row.current?percent(row.cagr):'기록 종료';
  const total=!row.current?`${row.observed}까지`:finite(row.cumulative)?`누적 ${percent(row.cumulative)}`:'가격 없음';
  button.append(line,html('span','etf-rate '+rateClass(row.current?row.cagr:null),rate),html('span','etf-name',row.name),
    html('span','etf-total '+rateClass(row.current?row.cumulative:null),total));
  button.setAttribute('aria-label',`${COUNTRIES[row.country]} ${row.ticker} ${row.name} 연환산 ${rate} ${total}`);
  return button;
}
function appendRows() {
  const fragment=document.createDocumentFragment(), groupOf=row => state.sort==='name'?null:sameTicker(row,state.query)?'입력한 티커':GROUPS[row.group];
  for (const row of state.visible.slice(state.listed,state.listed+LIST_STEP)) {
    const group=groupOf(row);
    if (group && group!==(state.listed?groupOf(state.visible[state.listed-1]):null)) {
      const heading=html('div','list-group',group);
      heading.append(html('span','',count(state.visible.filter(other => groupOf(other)===group).length)+'개'));fragment.append(heading);
    }
    fragment.append(listRow(row));state.listed++;
  }
  const left=state.visible.length-state.listed;
  moreRows.textContent=`${count(Math.min(left,LIST_STEP))}개 더 보기 · ${count(left)}개 남음`;
  moreRows.hidden=!left;fragment.append(moreRows);
  $('etf-list').append(fragment);
}
function renderList() {
  $('list-count').textContent=count(state.visible.length);
  $('etf-list').replaceChildren();$('etf-list').scrollTop=0;state.listed=0;
  if (state.visible.length) appendRows();
  else $('etf-list').append(html('div','empty-list','검색 결과가 없습니다. 검색어나 조건을 바꿔 보세요.'));
}
function linkSelection() {
  history.replaceState(null,'',state.selected?'#'+new URLSearchParams({etf:state.selected}).toString():location.pathname+location.search);
}
function select(id) {
  state.selected=id;state.rowsToShow=30;linkSelection();
  for (const button of $('etf-list').querySelectorAll('[data-id]')) button.setAttribute('aria-pressed',String(button.dataset.id===id));
  loadDetail();
}
function renderDetail() {
  if (!state.data) return;
  const {dates} = state.data, selected=state.byId.get(state.selected) ?? null;
  const rows=drawnRows().filter(row => loaded.has(row.id)).map(row => ({id:row.id,ticker:row.ticker,name:row.name,points:pointsFor(loaded.get(row.id),dates,state.start,state.end)}));
  const points=rows.find(row => row.id===state.selected)?.points ?? null;
  $('start-date').value=state.start;$('end-date').value=state.end;
  document.querySelectorAll('[data-period]').forEach(button => button.setAttribute('aria-pressed',String(button.dataset.period===state.period)));
  $('download').textContent=selected?`${selected.ticker} 기록 내려받기 (CSV) ↓`:`목록 ${count(state.visible.length)}개 내려받기 (CSV) ↓`;
  $('download').disabled=selected?!points:!state.visible.length;
  $('clear-selection').hidden=!selected;
  renderSummary(selected,points);
  for (const chart of CHARTS) renderChart(chart,rows,selected,points);
  renderTable(selected,points);
}
function renderSummary(row, points) {
  const container=$('selected-summary'),value=$('cum-value'),change=$('cum-change');
  container.replaceChildren();
  if (!row) {
    const total=state.visible.length;
    $('chart-title').textContent='ETF 연환산수익률 추이';
    $('chart-subtitle').textContent=total>COMPARED?`현재 목록 ${count(total)}개 중 위에서부터 ${COMPARED}개만 선으로 비교합니다.`:`현재 목록의 ETF ${count(total)}개를 비교합니다.`;
    container.append(html('p','summary-overview','ETF를 선택하면 수익률의 변화와 날짜별 기록이 자세히 표시됩니다.'));
    $('selection-note').textContent='차트의 선이나 ETF 목록을 클릭해 보세요.';
    $('cum-title').textContent='ETF 누적수익률 추이';
    value.textContent='';value.className='secondary-value';
    change.textContent='ETF를 선택하면 누적수익률과 기간 변화가 표시됩니다.';change.className='change-badge';return;
  }
  $('chart-title').textContent=`${row.ticker} · ${row.name}`;
  $('chart-subtitle').textContent=[COUNTRIES[row.country],STYLES[row.style] ?? '운용방식 미확인',!row.area||row.area==='미확인' ? '투자분야 미확인' : row.area].join(' · ');
  const last=points && recorded(points).at(-1),valid=points?.filter(p => finite(p.cumulative)) ?? [];
  const difference=key => {const known=valid.filter(p => finite(p[key]));return known.length>1?known.at(-1)[key]-known[0][key]:null;};
  const badge=(gap,waiting) => !points?(state.loading?'기록을 불러오는 중':'기록을 불러오지 못했습니다'):finite(gap)?`선택 기간 ${pp(gap)}`:waiting;
  const gap=difference('cagr'),total=difference('cumulative'),waiting=!valid.length?'계산할 가격 없음':'다음 관측부터 변화 비교';
  const box=html('div');
  box.append(html('div','selected-value '+rateClass(last?.cagr),percent(last?.cagr)));
  box.append(html('span','change-badge '+rateClass(gap),badge(gap,isYoung(last)?'이력 1년 미만':waiting)));
  const meta=html('div','selected-meta');
  meta.append(html('strong','',last?`수집일 ${last.date}`:points?'선택 기간에 수집된 기록 없음':'날짜별 기록'));
  meta.append(html('span','',`실제 시세 ${last?.actualDate ?? '미확인'} · 유효 관측 ${count(valid.length)}일`));
  container.append(box,meta);
  $('selection-note').textContent=isYoung(last)?'가격 이력이 1년 미만이면 연환산수익률을 표시하지 않습니다. 누적수익률을 확인하세요.'
    :last?.status==='latest_available'?'과거 가용 시세를 사용한 값입니다. 실제 시세 기준일을 확인하세요.'
    :valid.length===1?'현재 구간에 관측값이 1개 있어 점으로 표시합니다.':'관측값이 없는 날짜는 선으로 연결하지 않습니다.';
  $('cum-title').textContent=`${row.ticker} 누적수익률 추이`;
  value.textContent=percent(last?.cumulative);value.className='secondary-value '+rateClass(last?.cumulative);
  change.textContent=badge(total,waiting);change.className='change-badge '+rateClass(total);
}
function axisLabel(value, span) {
  const digits=span<5?1:0;
  return Number(value.toFixed(digits)).toLocaleString('ko-KR',{minimumFractionDigits:digits,maximumFractionDigits:digits})+'%';
}
function showMessage(chart, message) {
  $(chart.empty).hidden=!message;$(chart.empty).replaceChildren(html('span','',message));
}
function chartMessage(chart, selected, points, drawn) {
  if (selected ? points?.some(p => finite(p[chart.key])) : drawn) return '';
  if (state.loading && !(selected && points)) return '기록을 불러오는 중입니다.';
  if (!selected) return state.visible.length?'선택한 조건에 계산 가능한 관측값이 없습니다.':'검색 결과가 없습니다.';
  if (!points) return '수익률 기록을 불러오지 못했습니다.';
  if (points.every(p => p.status==='not_collected')) return '선택 기간에 수집된 기록이 없습니다.';
  if (points.some(isYoung)) return '이력이 1년 미만이라 연환산수익률이 없습니다.\n아래 누적수익률 차트를 확인하세요.';
  return '가격을 확인하지 못해 수익률을 계산할 수 없습니다.';
}
function renderChart(chart, rows, selectedRow, points) {
  const k=chart.key,svg=$(chart.svg);svg.replaceChildren();geometry.delete(k);$(chart.tip).hidden=true;
  const drawn=rows.filter(row=>row.points.some(p=>finite(p[k]))),dates=state.data.dates.filter(day=>day>=state.start&&day<=state.end);
  const compared=drawn.filter(row=>row.id!==state.selected).length;
  $(chart.compare).textContent=compared?`비교 ETF ${count(compared)}개 (현재 목록 상위 ${COMPARED}개까지)`:'비교 ETF 없음';
  svg.dataset.selected=state.selected??'';svg.dataset.seriesCount=String(drawn.length);
  showMessage(chart,chartMessage(chart,selectedRow,points,drawn.length));
  if (!drawn.length) return;
  const all=drawn.flatMap(row=>row.points.filter(p=>finite(p[k])).map(p=>p[k]));
  const focused=points?.filter(p=>finite(p[k])).map(p=>p[k]);
  const values=chart.fitSelected()&&focused?.length?focused:all;
  let lo=Infinity,hi=-Infinity;for(const value of values){lo=Math.min(lo,value);hi=Math.max(hi,value);}
  const padding=Math.max((hi-lo)*.13,Math.abs(hi)*.025,1);
  lo-=padding;hi+=padding;
  // 화면이 숨겨져 폭이 0이면 넓은 차트로 그려 두고, 다시 보이면 ResizeObserver가 실제 폭으로 다시 그립니다.
  const wide=$(chart.wrap).clientWidth||NARROW,size=wide<NARROW?{width:wide,height:Math.max(235,Math.round(wide*.62)),gap:6}:{width:1100,height:430,gap:12};
  const plot=wide<NARROW?{left:44,right:size.width-46,top:14,bottom:size.height-32}:{left:65,right:1028,top:25,bottom:368};
  svg.setAttribute('viewBox',`0 0 ${size.width} ${size.height}`);
  let first=dayTime(state.start),last=dayTime(state.end);
  if(first===last){first-=DAY/2;last+=DAY/2;}
  const x=day=>plot.left+(dayTime(day)-first)/(last-first)*(plot.right-plot.left);
  const y=value=>plot.bottom-(value-lo)/(hi-lo)*(plot.bottom-plot.top);
  const defs=node('defs'),clip=node('clipPath',{id:chart.clip});clip.append(node('rect',{x:plot.left-7,y:plot.top-7,width:plot.right-plot.left+14,height:plot.bottom-plot.top+14}));defs.append(clip);svg.append(defs);
  for(let i=0;i<=5;i++){
    const value=lo+(hi-lo)*i/5,yy=y(value);
    svg.append(node('line',{x1:plot.left,x2:plot.right,y1:yy,y2:yy,class:'grid-line'}));
    svg.append(node('text',{x:plot.left-size.gap,y:yy+4,'text-anchor':'end',class:'axis-text'},axisLabel(value,hi-lo)));
  }
  if(lo<0&&hi>0)svg.append(node('line',{x1:plot.left,x2:plot.right,y1:y(0),y2:y(0),class:'zero-line'}));
  const ticks=[...new Set([0,.25,.5,.75,1].map(f=>dates[Math.round((dates.length-1)*f)]))];
  for(const day of ticks)svg.append(node('text',{x:x(day),y:plot.bottom+size.gap+14,'text-anchor':'middle',class:'axis-text'},day.slice(5).replace('-','.')));
  const lines=node('g',{'clip-path':`url(#${chart.clip})`});
  // 기록이 촘촘하면 점이 선을 덮지 않도록 하루 간격에 맞춰 작게 그립니다.
  const dot=Math.max(1.75,Math.min(5,(plot.right-plot.left)*DAY/(last-first)*.3));
  drawn.sort((a,b)=>Number(a.id===state.selected)-Number(b.id===state.selected));
  for(const row of drawn){
    const selected=row.id===state.selected,color=selected?'#0c8072':seriesColor(row.id),opacity=selected?1:(selectedRow ? .13 : .42);
    const end=row.points.filter(p=>finite(p[k])).at(-1);
    for(const segment of segments(row.points,k)){
      const path=segment.map((p,i)=>`${i?'L':'M'}${x(p.date).toFixed(2)},${y(p[k]).toFixed(2)}`).join(' ');
      if(segment.length>1){
        const line=node('path',{d:path,stroke:color,'stroke-width':selected?3.5:1.15,opacity,class:'series-line','data-id':row.id});
        line.append(node('title',{},row.name+' · 클릭하여 강조'));lines.append(line);
      }
      if(selected||segment.length===1)for(const p of selected?segment:[segment[0]]){
        const hollow=p.status==='latest_available',radius=!selected?2.3:segment.length===1||p===end?5:hollow?Math.max(3,dot):dot;
        lines.append(node('circle',{cx:x(p.date),cy:y(p[k]),r:radius,fill:hollow?'white':color,stroke:color,'stroke-width':selected?2:1,opacity,class:'series-point','data-id':row.id}));
      }
    }
    if(selected)svg.append(node('text',{x:Math.min(x(end.date)+10,plot.right+8),y:Math.max(plot.top+10,Math.min(y(end[k])+4,plot.bottom-4)),class:'endpoint-label'},row.ticker));
  }
  svg.append(lines);
  const cross=node('line',{id:chart.cross,x1:0,x2:0,y1:plot.top,y2:plot.bottom,stroke:'#b7c7ce','stroke-dasharray':'3 4',visibility:'hidden','pointer-events':'none'});svg.append(cross);
  geometry.set(k,{rows:drawn,dates,size,plot,x,y,first,last});
}
function hideHover(chart) {$(chart.tip).hidden=true;$(chart.cross)?.setAttribute('visibility','hidden');}
function hover(event, chart) {
  const g=geometry.get(chart.key);if(!g)return;
  const k=chart.key,{rows,dates,size,plot,x,y,first,last}=g,rect=$(chart.svg).getBoundingClientRect();
  const px=(event.clientX-rect.left)/rect.width*size.width,py=(event.clientY-rect.top)/rect.height*size.height;
  if(px<plot.left||px>plot.right||py<plot.top||py>plot.bottom){hideHover(chart);return;}
  const time=first+(px-plot.left)/(plot.right-plot.left)*(last-first);
  const at=dates.reduce((best,date,i)=>Math.abs(dayTime(date)-time)<Math.abs(dayTime(dates[best])-time)?i:best,0),day=dates[at];
  const row=state.selected?rows.find(row=>row.id===state.selected):rows.reduce((best,row)=>{
    const p=row.points[at];if(!finite(p[k]))return best;
    const distance=Math.abs(y(p[k])-py);return !best||distance<best.distance?{...row,distance}:best;
  },null);
  if(!row){hideHover(chart);return;}
  const point=row.points[at],tip=$(chart.tip);tip.replaceChildren();
  tip.append(html('div','',`${row.ticker} · ${day} · ${chart.label}`),html('strong','',percent(point[k])),html('small','',`실제 시세 ${point.actualDate??'미확인'}`));
  if(point.status==='latest_available')tip.append(html('div','','과거 가용 시세 사용'));
  if(!finite(point[k]))tip.append(html('div','',isYoung(point)?'이력 1년 미만':'계산 불가 또는 미수집'));
  tip.hidden=false;
  const wrap=$(chart.wrap).getBoundingClientRect();
  tip.style.left=Math.max(5,Math.min(event.clientX-wrap.left+16,wrap.width-tip.offsetWidth-5))+'px';
  tip.style.top=Math.max(5,Math.min(event.clientY-wrap.top-tip.offsetHeight-12,wrap.height-tip.offsetHeight-5))+'px';
  const cross=$(chart.cross);cross.setAttribute('x1',x(day));cross.setAttribute('x2',x(day));cross.setAttribute('visibility','visible');
}
function renderTable(row, points) {
  const body=$('observations');body.replaceChildren();
  $('more-observations').hidden=true;
  if(!points){
    const tr=html('tr'),td=html('td','',!row?'ETF를 선택하면 날짜별 기록을 볼 수 있습니다.':state.loading?'기록을 불러오는 중입니다.':'수익률 기록을 불러오지 못했습니다.');td.colSpan=6;tr.append(td);body.append(tr);
    $('table-note').textContent=row?row.name:'차트 또는 목록에서 ETF를 선택해 주세요.';return;
  }
  const changes=new Map();let previous=null;
  for(const p of points){changes.set(p.date,finite(p.cagr)&&finite(previous)?p.cagr-previous:null);if(finite(p.cagr))previous=p.cagr;}
  const sorted=recorded(points).reverse(),saved=sorted.filter(p=>p.status!=='not_collected').length;
  for(const p of sorted.slice(0,state.rowsToShow)){
    const tr=html('tr'),cell=html('td'),link=html('a','',p.date);
    link.href=`https://github.com/roy888682/7emailskill/blob/main/data/etf-history/${p.date}.json`;link.target='_blank';link.rel='noopener';link.title='이 날짜에 저장한 원본 파일 보기';cell.append(link);
    const badge=html('span','status-pill '+(!finite(p.cumulative)?'missing':p.status==='latest_available'?'stale':''),STATUSES[p.status]+(isYoung(p)?' · 1년 미만':''));
    const statusCell=html('td');statusCell.append(badge);
    tr.append(cell,html('td',rateClass(p.cagr),percent(p.cagr)),html('td',rateClass(changes.get(p.date)),finite(p.cagr)?pp(changes.get(p.date)):'—'),html('td',rateClass(p.cumulative),percent(p.cumulative)),html('td','',p.actualDate??'—'),statusCell);body.append(tr);
  }
  $('table-note').textContent=`${row.name} · 기록 ${count(saved)}일 · 수익률 차이는 %p(퍼센트포인트)입니다. 수집일을 누르면 그날 저장한 원본 파일이 열립니다.`;
  if(!sorted.length){const tr=html('tr'),td=html('td','','선택 기간에 수집된 기록이 없습니다.');td.colSpan=6;tr.append(td);body.append(tr);}
  $('more-observations').hidden=sorted.length<=state.rowsToShow;
}

moreRows.addEventListener('click',appendRows);
new IntersectionObserver(entries=>{if(entries.at(-1).isIntersecting&&!moreRows.hidden)appendRows();},{root:$('etf-list'),rootMargin:'300px'}).observe(moreRows);
$('etf-list').addEventListener('click',event=>{const row=event.target.closest('[data-id]');if(row)select(row.dataset.id);});
for(const chart of CHARTS){
  $(chart.svg).addEventListener('click',event=>{const line=event.target.closest('[data-id]');if(line)select(line.dataset.id);});
  $(chart.svg).addEventListener('pointermove',event=>hover(event,chart));
  $(chart.svg).addEventListener('pointerleave',()=>hideHover(chart));
}
$('search').addEventListener('input',event=>{state.query=event.target.value;applyFilters(TYPING_PAUSE);});
$('countries').addEventListener('click',event=>{const button=event.target.closest('[data-country]');if(button){state.country=button.dataset.country;applyFilters();}});
$('kinds').addEventListener('click',event=>{const button=event.target.closest('[data-kind]');if(button){state.kind=button.dataset.kind;applyFilters();}});
$('eligible-only').addEventListener('change',event=>{state.eligibleOnly=event.target.checked;applyFilters();});
$('sort').addEventListener('change',event=>{state.sort=event.target.value;if(state.data){state.ordered=orderEtfs(state.data.etfs,state.sort);applyFilters();}});
$('clear-selection').addEventListener('click',()=>select(null));
$('focus-scale').addEventListener('change',event=>{state.focusScale=event.target.checked;renderDetail();});
$('periods').addEventListener('click',event=>{const button=event.target.closest('[data-period]');if(!button||!state.data)return;state.period=button.dataset.period;[state.start,state.end]=rangeFor(state.data.dates,state.period);state.rowsToShow=30;renderDetail();});
for(const id of ['start-date','end-date'])$(id).addEventListener('change',()=>{
  if(!state.data)return;
  const start=$('start-date').value,end=$('end-date').value;
  if(!start||!end||start>end){showNotice('시작일은 종료일보다 늦을 수 없습니다.',true);return;}
  if(start<state.data.dates[0]||end>state.data.dates.at(-1)){showNotice('저장된 날짜 범위 안에서 선택해 주세요.',true);return;}
  state.start=start;state.end=end;state.period='custom';state.rowsToShow=30;showStatus();renderDetail();
});
$('more-observations').addEventListener('click',()=>{state.rowsToShow+=50;renderDetail();});
$('download').addEventListener('click',()=>{
  if(!state.data)return;
  const row=state.byId.get(state.selected),fund=loaded.get(state.selected),{dates}=state.data;
  if(row&&!fund)return;
  const text=row?historyCsv(row,pointsFor(fund,dates,state.start,state.end)):listCsv(state.visible);
  const blob=new Blob([text],{type:'text/csv;charset=utf-8'}),url=URL.createObjectURL(blob),link=html('a');
  link.href=url;link.download=row?`etf-cagr-${row.id.replace(':','-')}-${state.start}-${state.end}.csv`:`etf-cagr-list-${dates.at(-1)}.csv`;link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
});
$('refresh').addEventListener('click',refresh);
let chartWidth=$('chart-wrap').clientWidth;
new ResizeObserver(()=>{const width=$('chart-wrap').clientWidth;if(width!==chartWidth&&Math.min(width,chartWidth)<NARROW)renderDetail();chartWidth=width;}).observe($('chart-wrap'));
document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh();});
setInterval(()=>{if(!document.hidden)refresh();},300000);
window.addEventListener('hashchange',()=>{const id=new URLSearchParams(location.hash.slice(1)).get('etf');if(state.byId.has(id))select(id);});
refresh();
