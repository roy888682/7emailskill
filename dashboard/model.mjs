export const DAY = 86400000;
export const COMPARED = 30; // 비교 선은 현재 목록의 위에서부터 이만큼만 그립니다.
export const KEPT_DAYS = 7; // 하루 이틀 수집에서 빠진 ETF는 마지막 값과 날짜로 제자리에 두고, 더 오래 빠지면 기록 종료로 봅니다.
const STATES = {c:'market_close', l:'latest_available', u:'unavailable', '-':'not_collected'};
const FORMAT_ERROR = '수익률 데이터 형식을 확인해 주세요.';
const twoDigits = new Intl.NumberFormat('ko-KR', {minimumFractionDigits:2, maximumFractionDigits:2});
const korean = new Intl.Collator('ko', {numeric:true});
export const finite = value => typeof value === 'number' && Number.isFinite(value);
export const percent = value => finite(value) ? `${value > 0 ? '+' : ''}${twoDigits.format(value)}%` : '—';
export const pp = value => finite(value) ? `${value > 0 ? '+' : ''}${twoDigits.format(value)}%p` : '비교 기록 없음';
export const dayTime = value => Date.parse(value + 'T00:00:00Z');
const isoDay = time => new Date(time).toISOString().slice(0,10);

function expand(column, size) {
  const values = Array.isArray(column) ? column : column?.codes?.map(code => column.values[code]);
  if (values?.length !== size || values.includes(undefined)) throw new Error(FORMAT_ERROR);
  return values;
}
// 목록의 네 묶음: 0 이력 1년 이상, 1 이력 1년 미만, 2 가격 없음, 3 기록 종료.
const groupOf = row => !row.current ? 3 : finite(row.cagr) ? 0 : finite(row.cumulative) ? 1 : 2;
export function readIndex(data) {
  if (data?.schema_version !== 2 || !Array.isArray(data.dates) || !Array.isArray(data.columns?.id)) throw new Error(FORMAT_ERROR);
  const names = Object.keys(data.columns), size = data.columns.id.length, latest = data.dates.at(-1);
  const columns = names.map(name => expand(data.columns[name], size));
  const etfs = columns[names.indexOf('id')].map((id, i) => {
    const row = Object.fromEntries(names.map((name, k) => [name, columns[k][i]]));
    Object.assign(row, {country:id.slice(0,2), ticker:id.slice(3), latest:row.observed === latest,
      current:dayTime(latest) - dayTime(row.observed) <= KEPT_DAYS * DAY});
    row.group = groupOf(row);
    row.text = `${row.name} ${row.ticker} ${row.area}`.toLocaleLowerCase();
    return row;
  });
  return {dates:data.dates, marketDates:data.market_dates, updatedAt:data.updated_at, etfs};
}
// 메일과 같은 순서: 1년 이상은 연환산, 1년 미만은 누적수익률이 높은 순이고 가격이 없는 ETF는 뒤에 둡니다.
export function orderEtfs(etfs, sort = 'return') {
  const byId = (a,b) => a.id < b.id ? -1 : a.id > b.id ? 1 : 0;
  const value = row => [row.cagr, row.cumulative, 0, 0][row.group];
  return [...etfs].sort(sort === 'name' ? (a,b) => korean.compare(a.name,b.name) || byId(a,b)
    : (a,b) => a.group - b.group || value(b) - value(a) || byId(a,b));
}
export const sameTicker = (row, query) => row.ticker === query.trim().toUpperCase();
export function filterEtfs(ordered, {country = 'all', kind = 'all', query = '', eligibleOnly = false} = {}) {
  const words = query.toLocaleLowerCase().split(/\s+/).filter(Boolean);
  const rows = ordered.filter(row => (country === 'all' || row.country === country)
    && (kind === 'all' || (kind === 'bond') === (row.bond === 1))
    && (!eligibleOnly || row.group === 0)
    && words.every(word => row.text.includes(word)));
  const exact = rows.filter(row => sameTicker(row,query));
  return exact.length ? [...exact, ...rows.filter(row => !sameTicker(row,query))] : rows;
}
export const fundFile = id => id.replace(/[^0-9A-Za-z.-]/g,'-') + '.json'; // src/etf_history.py의 fund_file과 같은 이름입니다.
// ETF 한 개의 기록 파일은 first부터 last까지 저장한 날짜마다 값을 하나씩 갖습니다.
export function readFund(data, row, dates) {
  const from = dates.indexOf(data?.first), size = dates.indexOf(data?.last) - from + 1;
  if (data?.schema_version !== 2 || data.id !== row.id || data.last !== row.observed || from < 0
    || [data.cagr, data.cumulative, data.lag, data.state].some(values => values?.length !== size)) throw new Error(FORMAT_ERROR);
  return {...data, from};
}
export function pointsFor(fund, dates, start, end) {
  const points = [];
  dates.forEach((date, index) => {
    if (date < start || date > end) return;
    const i = index - (fund?.from ?? dates.length), lag = fund?.lag[i], cagr = fund?.cagr[i] ?? null;
    points.push({date, cagr, cumulative:fund?.cumulative[i] ?? null, actualDate:finite(lag) ? isoDay(dayTime(date) - lag * DAY) : null,
      status:STATES[fund?.state[i]] ?? 'not_collected', eligible:finite(cagr)});
  });
  return points;
}
// 처음 저장한 날부터 마지막으로 저장한 날까지입니다. 목록에 추가되기 전의 날은 미수집 기록으로 보이지 않게 합니다.
export function recorded(points) {
  const saved = points.map(point => point.status !== 'not_collected');
  return points.slice(Math.max(saved.indexOf(true),0), saved.lastIndexOf(true) + 1);
}
export function segments(points, key = 'cagr') {
  const result = []; let segment = [];
  for (const point of points) {
    if (!finite(point[key])) {if (segment.length) result.push(segment); segment = []; continue;}
    if (segment.length && dayTime(point.date) - dayTime(segment.at(-1).date) > DAY) {result.push(segment); segment = [];}
    segment.push(point);
  }
  if (segment.length) result.push(segment);
  return result;
}
export function rangeFor(dates, period = 'all') {
  if (!dates.length) return ['', ''];
  const last = dates.at(-1);
  const start = period === 'all' ? dates[0] : isoDay(dayTime(last) - (Number(period) - 1) * DAY);
  return [start < dates[0] ? dates[0] : start, last];
}
function csv(table) {
  const safe = value => {
    let text = String(value ?? '');
    if (/^[=+@\-\t\r]/.test(text) && typeof value !== 'number') text = "'" + text;
    return `"${text.replaceAll('"','""')}"`;
  };
  return '\ufeff' + table.map(row => row.map(safe).join(',')).join('\r\n');
}
export const historyCsv = (row, points) => csv([
  ['수집일(KST)','국가','티커','종목명','연환산수익률(%)','누적수익률(%)','실제시세기준일','자료상태','이력1년이상'],
  ...recorded(points).map(p => [p.date,row.country,row.ticker,row.name,p.cagr,p.cumulative,p.actualDate,p.status,p.eligible])]);
export const listCsv = rows => csv([
  ['순서','국가','티커','종목명','투자분야','채권','연환산수익률(%)','누적수익률(%)','최초가격일','실제시세기준일','자료상태','이력1년이상','최근수집일(KST)'],
  ...rows.map((row,i) => [i + 1,row.country,row.ticker,row.name,row.area,row.bond === 1 ? '채권' : '',row.cagr,row.cumulative,row.start,row.end,
    row.status,finite(row.cagr),row.observed])]);
