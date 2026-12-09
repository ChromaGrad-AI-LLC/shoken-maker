/**
 * 商圏メーカー: 出店レポートを PDF にしてメールで送る ＋ 表示と申し込みを数える（Apps Script ウェブアプリ）
 *
 * 置き場所: hatsu.kawabata@chromagradai.com の Apps Script。正本はこのファイル（~/shoken_maker/gas/Code.gs）。
 * 受け口: POST（Content-Type: text/plain、本文は JSON）
 *   {type:"view"|"focus", sid, ind, lat, lng, r}            → 「表示」シートに1行
 *   {type:"lead", sid, email, timing, consent, ind, lat, lng, r, place, html, test}
 *                                                          → PDF を info@ から本人へ送り、「受け取り」シートに1行、info@ に通知
 * 悪用への備え（誰でも POST できる受け口なので）:
 *   - 本文は sanitize() で決まったタグだけ残し、属性・URL・メールアドレス・電話番号を消す（他人宛ての宣伝に使わせない）
 *   - 業種名・URL はこちらで組み立てる（相手の文字列を件名やリンクに入れない）
 *   - 1日の送信は DAILY_CAP 通まで、同じ宛先は1日 PER_RECIPIENT 通まで、10分以内の同じ宛先は送らない
 */
const SHEET_ID = '1pMsEo8Qb1ADAFt2-0CLzyMndXYXyh4W1fGFjqgItinU';
const FROM = 'info@chromagradai.com';
const FROM_NAME = '商圏メーカー（ChromaGrad AI）';
const NOTIFY = 'info@chromagradai.com';
const SITE = 'https://shoken-maker.vercel.app/';
const DAILY_CAP = 40;
const PER_RECIPIENT = 3;

// web/report.js の V2_INDUSTRIES と同じ ID と名前（件名に相手の文字列を入れないため、こちらで持つ）
const INDUSTRIES = {
  therapy: '整骨院・接骨院・整体・鍼灸', fitness: 'フィットネスジム', food: '飲食店', takeout: 'テイクアウト・持ち帰り',
  beauty: '美容室・理容室', cram: '学習塾', daycare: '保育・幼児教育', clinic: '内科などの診療所', dental: '歯科医院',
  nursing: '介護施設（有料老人ホーム）', homecare: '訪問介護', supermkt: '食品スーパー', drugstore: 'ドラッグストア',
  realestate: '不動産（賃貸仲介）',
};
const TIMINGS = ['3か月以内', '半年以内', '1年以内', '1年より先', 'まだ決めていない', 'すでに営業している'];
const ALLOWED = { div: 1, section: 1, p: 1, h2: 1, h3: 1, h4: 1, table: 1, tbody: 1, thead: 1, tr: 1, th: 1, td: 1,
  b: 1, strong: 1, span: 1, ul: 1, ol: 1, li: 1, br: 1, small: 1, em: 1 };

function doGet() {
  return json({ ok: true, service: 'shoken-maker-pdf' });
}

function doPost(e) {
  let d;
  try {
    d = JSON.parse(e.postData.contents);
  } catch (err) {
    return json({ ok: false, error: 'bad json' });
  }
  if (d.type === 'view' || d.type === 'focus') return logEvent(d);
  if (d.type === 'lead') return lead(d);
  return json({ ok: false, error: 'type' });
}

/** 初回だけエディタで実行する: スプレッドシートと Gmail の許可を出すため */
function authorize() {
  SpreadsheetApp.openById(SHEET_ID).getName();
  const aliases = GmailApp.getAliases();
  Logger.log('送り元に使える別名: ' + aliases.join(', '));
  if (aliases.indexOf(FROM) < 0) Logger.log('注意: ' + FROM + ' が Gmail の送り元に入っていない');
}

/** 自分宛てに試し送りする（テスト行として記録、通知は飛ばさない） */
function testSend() {
  const me = Session.getActiveUser().getEmail();
  return lead({ type: 'lead', test: true, sid: 'test', email: me, timing: 'まだ決めていない', consent: false,
    ind: 'therapy', lat: 35.0894, lng: 137.07472, r: 1500, place: '愛知県みよし市（試し送り）',
    html: '<div class="rp-head"><p class="rp-kicker">出店レポート｜試し送り</p><p class="rp-lead">これは試し送りです。<b>約1,520人</b></p></div>' });
}

function logEvent(d) {
  sheet('表示').appendRow([new Date(), d.type, ind(d.ind) ? d.ind : '', num(d.r, 300, 5000), num(d.lat, 20, 46),
    num(d.lng, 122, 154), str(d.sid, 40)]);
  return json({ ok: true });
}

function lead(d) {
  if (d.hp) return json({ ok: true }); // 人には見えない欄が埋まっている＝機械
  const email = str(d.email, 200).trim();
  if (!/^[^\s@<>"]+@[^\s@<>"]+\.[^\s@<>"]+$/.test(email)) return json({ ok: false, error: 'email' });
  const test = d.test === true;
  const lock = LockService.getScriptLock();
  lock.waitLock(10000);
  let skip = '';
  try {
    const props = PropertiesService.getScriptProperties();
    const day = Utilities.formatDate(new Date(), 'Asia/Tokyo', 'yyyyMMdd');
    const kDay = 'n_' + day;
    const kRcpt = 'r_' + day + '_' + digest(email.toLowerCase());
    const nDay = Number(props.getProperty(kDay) || 0);
    const nRcpt = Number(props.getProperty(kRcpt) || 0);
    const cache = CacheService.getScriptCache();
    const kRecent = 'e_' + digest(email.toLowerCase());
    if (nDay >= DAILY_CAP) skip = '1日の上限で未送信';
    else if (nRcpt >= PER_RECIPIENT) skip = '同じ宛先の1日の上限で未送信';
    else if (cache.get(kRecent)) skip = '10分以内の重複で未送信';
    else {
      cache.put(kRecent, '1', 600);
      props.setProperty(kDay, String(nDay + 1));
      props.setProperty(kRcpt, String(nRcpt + 1));
    }
  } finally {
    lock.releaseLock();
  }
  let status = skip;
  if (!skip) {
    try {
      sendReport(d, email);
      status = '送信済み';
    } catch (err) {
      status = '送信失敗: ' + String(err).slice(0, 200);
    }
  }
  const row = record(d, email, status, test);
  if (!test) {
    try { notifyTeam(row); } catch (err) { /* 通知の失敗で申し込みを落とさない */ }
  }
  return json({ ok: status === '送信済み', status: status });
}

function sendReport(d, email) {
  const label = INDUSTRIES[ind(d.ind)] || '商圏';
  const place = cleanText(str(d.place, 60)) || '指定の場所';
  const km = num(d.r, 300, 5000) ? (num(d.r, 300, 5000) / 1000).toFixed(1) : '';
  const url = reportUrl(d);
  const html = '<html><head><meta charset="utf-8"><style>' + PDF_CSS + '</style></head><body>' +
    sanitize(d.html) + '<p class="rp-foot">このPDFは商圏メーカー（' + SITE + '）で作成し、ChromaGrad AI, LLC がお送りしました。' +
    (url ? '地図で開く: ' + url : '') + '</p></body></html>';
  const pdf = Utilities.newBlob(html, MimeType.HTML, 'report.html').getAs(MimeType.PDF)
    .setName('出店レポート_' + label.replace(/[・（）()]/g, '') + '.pdf');
  const subject = '【商圏メーカー】' + label + 'の出店レポート（' + place.slice(0, 24) + (km ? '・半径' + km + 'km' : '') + '）';
  const body = [
    '商圏メーカーの出店レポートをお送りします。PDFを添付しています。',
    '',
    '業種: ' + label,
    '場所: ' + place + (km ? '（半径' + km + 'km）' : ''),
    url ? '地図で開く: ' + url : '',
    '',
    '数字の出どころと読み方は、レポートの最後に書いています。',
    '「この数字も知りたい」「ここが違う」があれば、このメールにそのまま返信してください。',
    '出店の集客や、お店で使うアプリのご相談もお受けしています。',
    '',
    '商圏メーカー ' + SITE,
    '運営 ChromaGrad AI, LLC https://chromagradai.com/about',
    FROM,
    '',
    '※ 商圏メーカーでPDFの送付を申し込まれた方にお送りしています。心当たりがない場合は、このメールを破棄してください。',
  ].filter(function (x, i, a) { return x !== '' || a[i - 1] !== ''; }).join('\n');
  GmailApp.sendEmail(email, subject, body, { from: FROM, name: FROM_NAME, replyTo: FROM, attachments: [pdf] });
}

function notifyTeam(row) {
  const lines = ['商圏メーカーでPDFの申し込みがありました。', ''];
  const head = ['日時', 'メール', '開業時期', 'ご案内の同意', '業種', '場所', '半径m', '緯度', '経度', 'レポートURL', '送信結果'];
  head.forEach(function (h, i) { lines.push(h + ': ' + row[i]); });
  lines.push('', '一覧: https://docs.google.com/spreadsheets/d/' + SHEET_ID + '/edit');
  GmailApp.sendEmail(NOTIFY, '[商圏メーカー] PDFの申し込み: ' + row[4] + '・' + row[5] + '・開業 ' + row[2], lines.join('\n'));
}

function record(d, email, status, test) {
  const row = [new Date(), email, TIMINGS.indexOf(d.timing) >= 0 ? d.timing : '', d.consent === true ? '同意' : '',
    INDUSTRIES[ind(d.ind)] || '', cleanText(str(d.place, 60)), num(d.r, 300, 5000), num(d.lat, 20, 46), num(d.lng, 122, 154),
    reportUrl(d), status, test ? 'テスト' : '', str(d.sid, 40)];
  sheet('受け取り').appendRow(row);
  return row;
}

// ---- 小道具 ----

function reportUrl(d) {
  const lat = num(d.lat, 20, 46), lng = num(d.lng, 122, 154), r = num(d.r, 300, 5000), i = ind(d.ind);
  if (lat === '' || lng === '') return '';
  return SITE + '?lat=' + lat.toFixed(5) + '&lng=' + lng.toFixed(5) + (r ? '&r=' + r : '') + (i ? '&ind=' + i : '');
}

function sanitize(html) {
  let h = String(html || '').slice(0, 40000);
  h = h.replace(/<(script|style|iframe|object|embed|svg|math|template|noscript|textarea|select)\b[\s\S]*?<\/\1\s*>/gi, '');
  h = h.replace(/<\/?([a-zA-Z0-9]+)([^>]*)>/g, function (m, tag, attrs) {
    const t = tag.toLowerCase();
    if (!ALLOWED[t]) return '';
    if (m.charAt(1) === '/') return '</' + t + '>';
    const c = attrs.match(/class="([a-z0-9 _-]{0,80})"/i);
    return '<' + t + (c ? ' class="' + c[1] + '"' : '') + '>';
  });
  return cleanText(h);
}

/** 本文から URL・メールアドレス・電話番号を消す（商圏メーカー自身のドメインは残す） */
function cleanText(s) {
  const KEEP = 'shoken-maker.vercel.app';
  return String(s || '')
    .split(KEEP).join('\u0000')
    .replace(/https?:\/\/[^\s<]*/gi, '')
    .replace(/[\w.+-]+@[\w-]+(\.[\w-]+)+/g, '')
    .replace(/\b(?:www\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:com|net|org|jp|io|co|info|biz|xyz|app|dev|me|ly|to|cc|ru|cn|top|site|online|shop)\b[^\s<]*/gi, '')
    .replace(/0\d{1,4}[-‐ー−]\d{1,4}[-‐ー−]\d{3,4}/g, '')
    .split('\u0000').join(KEEP);
}

function sheet(name) {
  return SpreadsheetApp.openById(SHEET_ID).getSheetByName(name);
}

function ind(v) {
  return INDUSTRIES[v] ? v : '';
}

function num(v, lo, hi) {
  const x = Number(v);
  return isFinite(x) && x >= lo && x <= hi ? x : '';
}

function str(v, n) {
  return String(v == null ? '' : v).slice(0, n);
}

function digest(s) {
  return Utilities.base64EncodeWebSafe(Utilities.computeDigest(Utilities.DigestAlgorithm.SHA_256, s)).slice(0, 22);
}

function json(o) {
  return ContentService.createTextOutput(JSON.stringify(o)).setMimeType(ContentService.MimeType.JSON);
}

const PDF_CSS = [
  'body{font-family:"Noto Sans JP","Hiragino Sans","Yu Gothic",sans-serif;font-size:10.5pt;color:#111;line-height:1.55}',
  '.rp-kicker{font-size:9pt;color:#2a78d6;font-weight:bold;margin:0}',
  '.rp-place{font-size:9pt;color:#666;margin:2px 0 6px}',
  '.rp-lead{font-size:12pt;margin:4px 0 8px}',
  '.rp-sec{border-top:1px solid #ddd;padding-top:6px;margin-top:10px}',
  'h3{font-size:11pt;margin:0 0 4px}',
  '.rp-no{background:#2a78d6;color:#fff;padding:0 6px;margin-right:4px;font-size:9pt}',
  '.rp-big{font-size:17pt;font-weight:bold;margin:2px 0}',
  '.rp-sub{font-size:9.5pt;margin:2px 0}',
  '.rp-how{font-size:8.5pt;color:#666;margin:2px 0}',
  '.rp-read{margin-top:4px;font-weight:bold}',
  '.rp-tbl{width:100%;border-collapse:collapse;font-size:9.5pt}',
  '.rp-tbl th{text-align:left;font-weight:normal;color:#555;width:48%;padding:2px 6px 2px 0;border-top:1px dashed #ddd}',
  '.rp-tbl td{padding:2px 0;border-top:1px dashed #ddd}',
  '.basis{font-size:8pt;border:1px solid #ccc;padding:0 4px;color:#555}',
  '.rp-foot{font-size:8pt;color:#777;border-top:1px solid #ddd;padding-top:6px;margin-top:10px}',
].join('\n');
