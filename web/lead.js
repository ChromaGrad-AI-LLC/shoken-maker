// 出店レポートの「PDF をメールで受け取る」と、表示・申し込みの計測。
// 受け口は Apps Script のウェブアプリ（gas/Code.gs）。LEAD_ENDPOINT が空のあいだは欄を出さず、何も送らない。
// 測るもの: 表示（レポートが出たセッション）→ 入力欄を触った → 申し込み。割合はスプレッドシートの「集計」で読む。
export const LEAD_ENDPOINT = "https://script.google.com/macros/s/AKfycbzU3AZyHpFHfamNzKBgeqKKJkH6biK2PT30vwRFgM0jjU2S0MTQMOCI_Ji8FUpS9YOo/exec";

const sid = (() => {
  const make = () => Math.random().toString(36).slice(2, 12);
  try {
    let s = sessionStorage.getItem("sm_sid");
    if (!s) sessionStorage.setItem("sm_sid", (s = make()));
    return s;
  } catch {
    return make();
  }
})();
// 試し（?leadtest）と手元（localhost）の表示は数えない。申し込みはテスト行として記録する
const isTest = new URLSearchParams(location.search).has("leadtest") || /^(localhost|127\.0\.0\.1)$/.test(location.hostname);

function post(obj) {
  if (!LEAD_ENDPOINT || (isTest && obj.type !== "lead")) return Promise.resolve();
  // 応答は読まない（別オリジンへの no-cors）。text/plain にしてプリフライトを起こさない
  return fetch(LEAD_ENDPOINT, {
    method: "POST", mode: "no-cors", keepalive: true,
    headers: { "Content-Type": "text/plain;charset=utf-8" },
    body: JSON.stringify({ sid, ...obj }),
  }).catch(() => {});
}

// 表示: 半径のスライダーを動かすたびに描き直されるので、2.5秒同じ内容が出ていたら1回と数える
const seen = new Set();
let viewTimer = null;
export function trackView(ctx) {
  clearTimeout(viewTimer);
  viewTimer = setTimeout(() => {
    const k = `${ctx.ind}|${ctx.lat.toFixed(3)}|${ctx.lng.toFixed(3)}|${ctx.r}`;
    if (seen.has(k) || seen.size >= 20) return;
    seen.add(k);
    post({ type: "view", ...ctx, test: isTest });
  }, 2500);
}

/**
 * 入力欄をつなぐ。getCtx() は今のレポートの {ind, lat, lng, r} を返す（無ければ null）。
 */
export function setupLeadForm(getCtx) {
  const form = document.getElementById("pdfForm");
  if (!form) return;
  if (!LEAD_ENDPOINT) {
    form.hidden = true;
    return;
  }
  form.hidden = false;
  const email = document.getElementById("pdfEmail");
  const timing = document.getElementById("pdfTiming");
  const consent = document.getElementById("pdfConsent");
  const hp = document.getElementById("pdfHp");
  const btn = document.getElementById("pdfBtn");
  const msg = document.getElementById("pdfMsg");
  let focused = false;
  email.addEventListener("focus", () => {
    if (focused) return;
    focused = true;
    const c = getCtx();
    post({ type: "focus", ...(c || {}), test: isTest });
  });
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const c = getCtx();
    const report = document.getElementById("report");
    if (!c || !report) return;
    if (!email.checkValidity() || !timing.value) {
      msg.hidden = false;
      msg.textContent = "メールアドレスと開業の予定を入れてください。";
      return;
    }
    const placeEl = report.querySelector(".rp-place");
    const place = placeEl ? placeEl.textContent.split("・")[0].trim() : "";
    btn.disabled = true;
    msg.hidden = false;
    msg.textContent = "PDF を作って送っています…（10秒ほど）";
    await post({
      type: "lead", ...c, place, email: email.value.trim(), timing: timing.value,
      consent: consent.checked, hp: hp.value, html: report.innerHTML, test: isTest,
    });
    msg.hidden = false;
    msg.textContent = `${email.value.trim()} に送りました。数分で届きます。届かないときは、迷惑メールのフォルダもご確認ください。`;
    setTimeout(() => { btn.disabled = false; }, 15000);
  });
}
