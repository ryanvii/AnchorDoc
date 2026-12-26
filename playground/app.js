'use strict';
const $ = id => document.getElementById(id);
const params = new URLSearchParams(location.search);
const zh = params.get('lang') === 'zh';
const copy = {
  play: '在线体验', star: 'GitHub 收藏', first: '页码对了，', second: '年份呢？',
  lead: '对照苹果资产负债表，检查答案里的两个数字。', wrong: '年份错位', math: '计算错误', good: '正确答案',
  file: '苹果公司 · 2024 财年报表', page: 'PDF 第 2 页 ↗',
  selected: '草稿取数', expected: '2024 年原值', crop: 'PDF 原页节选',
  ready: '等待核验', hint: '蓝色标记是草稿使用的数字。看看它们上方的年份，再核验答案。',
  answer: '待核验的答案', reset: '↺ 重置', question: '2024 年，苹果公司的流动资产扣除存货后是多少？',
  unit: '单位为百万美元 · 截至 2024 年 9 月 28 日', assets: '流动资产总额', stock: '− 存货', total: '草稿结果',
  help: '可切换两列中的金额，或直接修改结果。', verify: '对照原文核验',
  how: '演示原理与限制', method: '这里使用预设案例。AnchorDoc 已用 Python 核验两行数据的四种取值组合。页面读取这些核验记录，并在浏览器内检查整数减法。无需上传文件，不调用大模型。',
  feedback: '反馈问题 ↗', records: '核验记录 ↗', reproduce: '用 Python 复现 ↗', cta: '试试自己的 PDF ↗',
};
if (zh) {
  document.documentElement.lang = 'zh';
  document.title = 'AnchorDoc · PDF 核验体验';
  $('record').textContent = 'Qwen2.5 1.5B 原始回答 ↗';
  $('lang').lang = 'en';
  $('lang').textContent = 'English';
  $('lang').href = '?lang=en';
  document.querySelectorAll('[data-t]').forEach(el => { el.textContent = copy[el.dataset.t]; });
  document.querySelector('.cases').setAttribute('aria-label', '示例');
  document.querySelector('.paper img').alt = '苹果 2024 财年财务报表第 2 页，流动资产总额与存货对照表。';
}
const t = (en, cn) => zh ? cn : en;
const fmt = n => n.toLocaleString('en-US');
const presets = ['wrong','math','good'];
const fields = ['assets','stock'];
const years = ['2024','2023'];
let data;
let checked = false;
let action = 'verify';

function readTotal() {
  const input = $('total').value.trim();
  if (!/^-?(?:\d+|\d{1,3}(?:,\d{3})+)$/.test(input)) return null;
  return Number(input.replaceAll(',', ''));
}

function highlight(year, row, color) {
  // Coordinates on the pinned 1608 x 678 crop. Keep overlays proportional at every size.
  const mark = document.createElement('span');
  mark.className = 'mark ' + color;
  const x = year === '2024' ? 1152 : 1375;
  const y = {header:204, assets:619, stock:534}[row];
  mark.style.cssText = `left:` + (100*x/1608) + '%;top:' + (100*y/678) +
    '%;width:12.25%;height:' + (row === 'header' ? 10.35 : 6.1) + '%';
  $('paper').append(mark);
}

function render() {
  const [a,b] = fields.map(key => Number($(key).value));
  const total = readTotal();
  const check = data.checks[`2024/${a}/${b}`];
  const target = data.checks[`2024/${data.cells.assets[2024]}/${data.cells.stock[2024]}`];
  const mismatch = check.verdict !== 'VERIFIED';
  const failed = mismatch || total !== target.result;
  const mode = checked ? (failed ? 'error' : 'ok') : '';
  document.querySelector('.source').className = 'source panel ' + mode;
  document.querySelectorAll('.mark').forEach(el => el.remove());
  if (checked) highlight('2024','header','good');
  if (checked && mismatch) highlight('2023','header','bad');
  fields.forEach((key,i) => {
    const valid = check.matched[i];
    if (checked) highlight('2024',key,'good');
    if (!checked || !valid) highlight(valid ? '2024':'2023',key,checked ? 'bad':'');
  });
  $('expected').hidden = !(checked && mismatch);
  $('legend').textContent = !checked ? t('Selected cells',copy.selected) :
    mismatch ? t('2023 inputs','误取的 2023 年数据') : t('2024 inputs confirmed','2024 年取数正确');
  if (checked && !mismatch) document.querySelector('.source').classList.add('matched');
  $('symbol').textContent = checked ? (failed ? '!' : '✓') : 'i';
  $('code').textContent = '';
  $('equation').textContent = '';
  action = 'verify';
  if (!checked) {
    $('status').textContent = t('Ready to check', copy.ready);
    $('reason').textContent = t('The highlighted cells are the inputs to the draft. Check the year above each one.', copy.hint);
  } else {
    $('code').textContent = mismatch ? check.errors[0] : failed ? 'FORMULA_MISMATCH' : 'VERIFIED';
    $('status').textContent = mismatch ? t('Wrong year','年份错位') :
      failed ? t('Incorrect total','计算结果错误') : t('Both cells and total verified','取数和计算均通过');
    const actual = t('2024 calculation','2024 年复算');
    $('equation').textContent = `${actual}   ·   ${fmt(data.cells.assets[2024])} − ${fmt(data.cells.stock[2024])} = ${fmt(target.result)}`;
    if (mismatch) {
      const count = check.matched.filter(v => !v).length;
      const why = count === 2 ? t('Both inputs are from 2023.', '两个数字都取自 2023 年。') :
        !check.matched[0] ? t('Current assets came from 2023.', '流动资产总额取自 2023 年。') : t('Inventories came from 2023.', '存货取自 2023 年。');
      $('reason').textContent = why + ' ' + (total === a-b ? t('The subtraction is correct for those cells.', '按这两个数字相减，算术本身正确。') :
        t('The total also disagrees with the selected cells.', '草稿结果与所选数字的差也不一致。'));
    } else {
      $('reason').textContent = failed ? t('The inputs match the PDF. Check the subtraction.', '原文数字正确，请核对减法结果。') :
        t('Current assets and inventories match page 2, lines 16 and 14.', '流动资产总额和存货对应第 2 页提取文本的第 16 行和第 14 行。');
    }
    action = failed ? 'fix' : 'again';
  }
  $('verify').firstElementChild.textContent = {
    verify: t('Verify against PDF',copy.verify),
    fix: t('Apply correction & recheck','使用正确数据并复核'),
    again: t('Try the wrong year','再试一次年份错位')
  }[action];
}
function loadExample(preset, verifyNow=false) {
  checked = verifyNow;
  const y = preset === 'wrong' ? 2023 : 2024;
  fields.forEach(key => { $(key).value = data.cells[key][y]; });
  const total = data.cells.assets[y] - data.cells.stock[y];
  // The math preset replays the FY2024 response in benchmarks/apple-reader.json.
  const isReplay = preset === 'math';
  $('total').value = fmt(isReplay ? 143566 : total);
  $('record').hidden = !isReplay;
  $('tip').textContent = isReplay ? t('Recorded answer from', '本次实测记录见') :
    t('Choose either column’s values or edit the total.', copy.help);
  $('total').setCustomValidity('');
  presets.forEach(id => $(id).setAttribute('aria-pressed',String(id === preset)));
  render();
}

async function init() {
  const response = await fetch('./evidence.json');
  if (!response.ok) throw new Error('Missing evidence');
  data = await response.json();
  $('pdf').href = data.source + '#page=2';
  fields.forEach(key => years.forEach(y => {
    const v = data.cells[key][y];
    $(key).add(new Option(fmt(v),String(v)));
  }));
  presets.forEach(id => $(id).onclick = () => loadExample(id));
  $('reset').onclick = () => loadExample('wrong');
  $('form').oninput = () => {
    $('total').setCustomValidity('');
    $('record').hidden = true;
    $('tip').textContent = t('Choose either column’s values or edit the total.', copy.help);
    presets.forEach(id => $(id).setAttribute('aria-pressed','false'));
    checked = false;
    render();
  };
  $('form').onsubmit = event => {
    event.preventDefault();
    if (readTotal() === null) {
      $('total').setCustomValidity(t('Enter a whole number in USD millions.', '请以百万美元为单位输入整数。'));
      $('total').reportValidity();
      return;
    }
    if (action === 'fix') loadExample('good',true);
    else if (action === 'again') loadExample('wrong');
    else { checked = true; render(); }
    if (window.innerWidth <= 970) $('result').scrollIntoView({block:'center'});
  };
  loadExample('wrong');
  $('verify').disabled = false;
}
init().catch(() => {
  $('verify').disabled = true;
  $('status').textContent = t('Evidence unavailable','核验记录加载失败');
  $('reason').textContent = t('Reload the page over HTTPS or localhost.', '请通过 HTTPS 或本地服务器重新加载页面。');
});
