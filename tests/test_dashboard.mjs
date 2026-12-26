import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {COMPARED,KEPT_DAYS,readIndex,orderEtfs,filterEtfs,fundFile,readFund,pointsFor,recorded,segments,rangeFor,historyCsv,listCsv,percent,pp} from '../dashboard/model.mjs';

const DATES=['2026-11-10','2026-11-11','2026-11-12'];
// [id, 이름, 투자분야, 채권, 연환산, 누적, 마지막 수집일]
function index(rows,dates=DATES){
  const column=position=>rows.map(row=>row[position]);
  const coded=values=>({values:[...new Set(values)],codes:values.map(value=>[...new Set(values)].indexOf(value))});
  return {schema_version:2,dates,updated_at:'2026-11-12T09:40:00+09:00',market_dates:{KR:'2026-11-11',US:'2026-11-11'},columns:{
    id:column(0),name:column(1),area:coded(column(2)),style:coded(rows.map(()=>'Passive')),bond:column(3),cagr:column(4),cumulative:column(5),
    start:rows.map(()=>'2020-01-02'),end:coded(rows.map(()=>'2026-11-11')),status:coded(column(5).map(value=>value===null?'unavailable':'market_close')),
    observed:coded(rows.map(row=>row[6]??dates.at(-1)))}};
}
const MARKET=[
  ['KR:069500','KODEX 200','코스피200',0,9.5,300],
  ['KR:114260','KODEX 국고채3년','채권·국채',1,3.1,40],
  ['KR:999999','예시 신규 ETF','분류 미확인',0,null,-4.25],
  ['US:BIG','Example 2X Semiconductor ETF','미국반도체',0,110.5,900],
  ['US:GONE','Closed Fund','기술',0,500,700,'2026-11-04'],
  ['US:NEW','New Income ETF','옵션 인컴',0,null,250],
  ['US:NONE','Bond Fund without prices','채권',1,null,null],
  ['US:OLD','Row saved without a bond flag','',null,-12.5,-30],
  ['US:SEMI','Semi Fund','미국반도체',0,8,20]];
const ids=rows=>rows.map(row=>row.id);
const market=(sort)=>orderEtfs(readIndex(index(MARKET)).etfs,sort);

test('the complete market is listed in the order of the mail',()=>{
  // 1년 이상은 연환산, 1년 미만은 누적, 가격 없음, 기록이 끝난 ETF 순서입니다.
  assert.deepEqual(ids(market()),['US:BIG','KR:069500','US:SEMI','KR:114260','US:OLD','US:NEW','KR:999999','US:NONE','US:GONE']);
  assert.deepEqual(ids(filterEtfs(market())),ids(market()));
  assert.deepEqual(market().map(row=>row.group),[0,0,0,0,0,1,1,2,3]);
  assert.deepEqual(ids(market('name')).slice(0,3),['KR:999999','US:NONE','US:GONE']);
});
test('a fund missing from one collection keeps its place with its last value and date',()=>{
  const rows=readIndex(index([['US:A','A','',0,5,5],['US:B','B','',0,9,9,'2026-11-05'],['US:C','C','',0,99,99,'2026-11-04']])).etfs;
  assert.deepEqual(ids(orderEtfs(rows)),['US:B','US:A','US:C']);
  assert.deepEqual(rows.map(row=>[row.latest,row.current]),[[true,true],[false,true],[false,false]]);
});
test('country, bond, one-year and search filters combine',()=>{
  const found=options=>ids(filterEtfs(market(),options));
  assert.deepEqual(found({country:'KR'}),['KR:069500','KR:114260','KR:999999']);
  assert.deepEqual(found({kind:'bond'}),['KR:114260','US:NONE']);
  assert.deepEqual(found({kind:'other',country:'US'}),['US:BIG','US:SEMI','US:OLD','US:NEW','US:GONE']);
  assert.deepEqual(found({eligibleOnly:true}),['US:BIG','KR:069500','US:SEMI','KR:114260','US:OLD']);
  assert.deepEqual(found({query:' 반도체 '}),['US:BIG','US:SEMI']);
  assert.deepEqual(found({query:'국고채 kodex'}),['KR:114260']);
  assert.deepEqual(found({query:'국고채',kind:'other'}),[]);
  assert.deepEqual(found({query:'114260'}),['KR:114260']);
});
test('an exact ticker comes before higher returns that only contain the text',()=>{
  assert.deepEqual(ids(filterEtfs(market(),{query:'semi'})),['US:SEMI','US:BIG']);
  assert.deepEqual(ids(filterEtfs(market(),{query:'sem'})),['US:BIG','US:SEMI']);
});
test('a damaged index is refused instead of being shown shifted',()=>{
  const damaged=change=>{const data=index(MARKET);change(data);return ()=>readIndex(data);};
  assert.throws(damaged(data=>data.columns.name.pop()));
  assert.throws(damaged(data=>data.columns.area.codes.pop()));
  assert.throws(damaged(data=>{data.columns.area.codes[0]=99;}));
  assert.throws(damaged(data=>{data.schema_version=1;}));
  assert.throws(()=>readIndex(null));
  assert.deepEqual(readIndex(index([],[])).etfs,[]);
});

const FUND={schema_version:2,id:'US:X',first:'2026-11-10',last:'2026-11-12',cagr:[12,null,14],cumulative:[41121.04232525671,null,40000],lag:[1,null,0],state:'l-c'};
const ROW={id:'US:X',observed:'2026-11-12'};
const fund=(changes={},dates=DATES)=>readFund({...FUND,...changes},{...ROW,observed:changes.last??ROW.observed},dates);

test('missing and unavailable observations remain gaps, never zeros or carried prices',()=>{
  const points=pointsFor(fund({cagr:[12,null,null],cumulative:[30,null,null],lag:[1,null,null],state:'l-u'}),DATES,'2026-11-10','2026-11-12');
  assert.deepEqual(points.map(p=>p.actualDate),['2026-11-09',null,null]);
  assert.deepEqual(points.map(p=>p.cagr),[12,null,null]);
  assert.deepEqual(points.map(p=>p.cumulative),[30,null,null]);
  assert.deepEqual(points.map(p=>p.status),['latest_available','not_collected','unavailable']);
});
test('a fund added later starts on its first saved day and a removed one ends on its last',()=>{
  const dates=['2026-11-08','2026-11-09',...DATES,'2026-11-13'];
  const points=pointsFor(fund({},dates),dates,'2026-11-08','2026-11-13');
  assert.deepEqual(points.map(p=>p.cumulative),[null,null,41121.04232525671,null,40000,null]);
  assert.deepEqual(recorded(points).map(p=>p.date),DATES);
  assert.deepEqual(recorded(pointsFor(fund({},dates),dates,'2026-11-08','2026-11-09')),[]);
  assert.deepEqual(pointsFor(undefined,DATES,'2026-11-12','2026-11-12').map(p=>p.status),['not_collected']);
});
test('a fund file that does not match the index is refused',()=>{
  for(const data of [{...FUND,id:'US:Y'},{...FUND,state:'l-'},{...FUND,cagr:[12]},{...FUND,first:'2026-11-01'},{...FUND,last:'2026-11-11'},{...FUND,schema_version:1},null])
    assert.throws(()=>readFund(data,ROW,DATES));
});
test('a fund file has the name the site build gives it',()=>{
  assert.deepEqual(['US:PRN','KR:0005G0','US:BRK.B','US:../A$B'].map(fundFile),['US-PRN.json','KR-0005G0.json','US-BRK.B.json','US-..-A-B.json']);
});
test('less than one year of prices has a cumulative return but no annualized one',()=>{
  const points=pointsFor(fund({cagr:[null,null,110],cumulative:[250,251,252],lag:[1,1,1],state:'ccc'}),DATES,'2026-11-10','2026-11-12');
  assert.deepEqual(points.map(p=>p.eligible),[false,false,true]);
  assert.deepEqual(segments(points).map(s=>s.length),[1]);
  assert.deepEqual(segments(points,'cumulative').map(s=>s.length),[3]);
});
test('chart segments break at unavailable observations and missing calendar days',()=>{
  const points=[{date:'2026-11-01',cagr:10},{date:'2026-11-02',cagr:11},{date:'2026-11-03',cagr:null},{date:'2026-11-04',cagr:9},{date:'2026-11-07',cagr:12}];
  assert.deepEqual(segments(points).map(s=>s.length),[2,1,1]);
  assert.equal(segments([{date:'2026-11-01',cagr:0}])[0][0].cagr,0);
});
test('date ranges anchor on last saved date and keep one-day observations',()=>{
  assert.deepEqual(rangeFor(['2026-10-01','2026-11-12'],'30'),['2026-10-14','2026-11-12']);
  assert.deepEqual(rangeFor(['2026-11-12'],'all'),['2026-11-12','2026-11-12']);
  assert.deepEqual(rangeFor([]),['','']);
});
test('history CSV preserves unrounded data and escapes spreadsheet formulas and commas',()=>{
  const row={country:'US',ticker:'X',name:'=HYPERLINK("bad"),x'};
  const csv=historyCsv(row,[{date:'2026-11-11',status:'not_collected'},{date:'2026-11-12',cagr:12.3456789012345,cumulative:134.56789012345,actualDate:'2026-11-10',status:'latest_available',eligible:true}]);
  assert.ok(csv.startsWith('\ufeff"수집일(KST)"'));
  assert.equal(csv.split('\r\n').length,2);
  assert.ok(csv.includes('"\'=HYPERLINK(""bad""),x","12.3456789012345","134.56789012345","2026-11-10","latest_available","true"'));
});
test('list CSV carries the latest exact values of the whole list in its order',()=>{
  const lines=listCsv(market()).split('\r\n');
  assert.equal(lines.length,MARKET.length+1);
  assert.equal(lines[1],'"1","US","BIG","Example 2X Semiconductor ETF","미국반도체","","110.5","900","2020-01-02","2026-11-11","market_close","true","2026-11-12"');
  assert.equal(lines[4],'"4","KR","114260","KODEX 국고채3년","채권·국채","채권","3.1","40","2020-01-02","2026-11-11","market_close","true","2026-11-12"');
  assert.ok(lines[7].includes('"예시 신규 ETF","분류 미확인","","","-4.25"')&&lines[7].includes('"false"'));
  assert.ok(lines[9].endsWith('"2026-11-04"'));
});
test('values are rounded only for display',()=>{
  assert.equal(percent(41121.04232525671),'+41,121.04%');
  assert.equal(percent(null),'—');
  assert.equal(percent(0),'0.00%');
  assert.equal(pp(-0.126),'-0.13%p');
});
test('the page states the real limits and has every control the script uses',()=>{
  const page=readFileSync(new URL('../dashboard/index.html',import.meta.url),'utf8'),script=readFileSync(new URL('../dashboard/app.mjs',import.meta.url),'utf8');
  assert.ok(page.includes(`현재 목록의 위에서부터 ${COMPARED}개까지만`));
  assert.ok(page.includes(`${KEPT_DAYS}일 넘게 수집되지 않으면`));
  const used=[...script.matchAll(/\$\('([a-z-]+)'\)/g)].map(match=>match[1]);
  assert.ok(used.length>20);
  for(const id of used)assert.ok(page.includes(`id="${id}"`),id);
  assert.ok(!/id="eligible-only"[^>]*checked/.test(page));
});
