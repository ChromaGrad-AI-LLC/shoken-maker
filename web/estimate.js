// 立地×業種の推定売上と生存率。純関数のみ。数値定数はここに置かず、
// すべて units.json (scripts/build_units.py が生成) から引数で渡す。
//
// 中心的な考え方:
//   需要側推定 = その商圏が養える1店あたりの額
//   供給側推定 = その規模の店が全国平均並みに立てる額
//   需給ギャップ = 需要側 / 供給側
// ギャップが1を下回るほど「商圏の取り分が、店の規模に対して足りない」。
// これが廃業ハザードの入力になる。

// ---------------------------------------------------------------------------
// 根拠の階層
//
// すべての数値は根拠の印を持ち、導出値は入力の**最弱の印を継ぐ**。
// 推定月商は公的統計だけから出るが、余命は弾力性βが仮置きなので仮置きになる。
// UI はこの印をそのまま表示する（強い数字と弱い数字を混ぜて出さないため）。
// ---------------------------------------------------------------------------

export const OFFICIAL = "official"; // 公表統計の値そのもの
export const DERIVED = "derived"; // 公表統計だけから計算した値
export const PROVISIONAL = "provisional"; // 較正データが無く仮置きの値

const RANK = { [OFFICIAL]: 0, [DERIVED]: 1, [PROVISIONAL]: 2 };

export const BASIS_LABEL = {
  [OFFICIAL]: "公表統計",
  [DERIVED]: "公表統計から導出",
  [PROVISIONAL]: "仮置き（未較正）",
};

/** 印の合成。最も弱いものを返す。印が1つも無ければ null。 */
export function weakest(...bases) {
  const xs = bases.filter((b) => b != null);
  if (!xs.length) return null;
  return xs.reduce((a, b) => (RANK[b] > RANK[a] ? b : a));
}

// ---------------------------------------------------------------------------
// 需要の担い手
//
// 「圏内の需要」を何で測るかは業種で違う。ここを一律に常住人口にすると、
// 繁華街の飲食店とベッドタウンの食料品店が同じ物差しで測られて壊れる。
//
//   household  1世帯あたり年間支出 × 圏内世帯数（家計調査ベース。買い回り品）
//   daytime    1人あたり年間支出 × 昼間人口代理（外食・サービス。そこに居る人が客）
//   resident   1人あたり年間支出 × 常住人口（医療・介護。住民が客）
//
// 昼間人口代理 = 常住人口 + 全産業従業者数（競合チェッカーと同じ定義）。
// これは代理指標であって昼間人口そのものではない: 同じ区画に住みかつ働く人を
// 二重に数え、買い物客・観光客を含まない。
// ---------------------------------------------------------------------------

export const HOUSEHOLD = "household";
export const DAYTIME = "daytime";
export const RESIDENT = "resident";

/**
 * 需要の担い手の頭数を返す。
 * circle = { pop, hh, daytimePop } （すべて円内の集計値）
 */
export function demandCarriers(circle, base) {
  switch (base) {
    case HOUSEHOLD:
      return circle.hh;
    case DAYTIME:
      return circle.daytimePop;
    case RESIDENT:
      return circle.pop;
    default:
      throw new Error(`unknown demand base: ${base}`);
  }
}

// ---------------------------------------------------------------------------
// 需要側推定
// ---------------------------------------------------------------------------

/**
 * 圏内の年間需要総額と、1店あたりの取り分。
 *
 * unit = {
 *   base:        HOUSEHOLD | DAYTIME | RESIDENT
 *   spendPerYen: 担い手1単位あたりの年間支出額(円)
 *   capture:     圏内需要のうちその円の店が取れる割合(0..1]。1未満なのは
 *                客が円外の店にも流れるため。逆に円外から流入もするので、
 *                これは純流出入をまとめた1本の係数になっている。
 *   basis:       spendPerYen の根拠の印
 *   captureBasis: capture の根拠の印
 * }
 *
 * est=0（円内に同業店が無い）のとき1店あたりは定義できないので null を返す。
 * 「店が無い＝取り放題」ではない（人口0の山中と、人口1万の空白地帯は違う）。
 */
export function demandSide(circle, est, unit) {
  const carriers = demandCarriers(circle, unit.base);
  const total = carriers * unit.spendPerYen * unit.capture;
  return {
    carriers,
    totalDemand: total,
    perStore: est > 0 ? total / est : null,
    basis: weakest(DERIVED, unit.basis, unit.captureBasis),
  };
}

// ---------------------------------------------------------------------------
// 供給側推定
// ---------------------------------------------------------------------------

/**
 * 店舗規模から見た1店あたり年商。商圏に依存しない。
 *
 * unit.salesPerEmployee = 当該業種の従業者1人あたり年間売上高(円)
 *   （経済センサス-活動調査の産業別 売上高 ÷ 従業者数）
 *
 * emp/est = 平均店舗規模。メッシュ統計は個々の店の規模を持たないので、
 * ここで出るのは「円内の同業店の平均像」であって特定の店ではない。
 */
export function supplySide(circle, est, emp, unit) {
  if (!(est > 0)) return { avgSize: null, perStore: null, basis: null };
  const avgSize = emp / est;
  return {
    avgSize,
    perStore: avgSize * unit.salesPerEmployee,
    basis: weakest(DERIVED, unit.salesBasis),
  };
}

// ---------------------------------------------------------------------------
// 需給ギャップ
// ---------------------------------------------------------------------------

/**
 * 需要側 / 供給側。
 *   < 1  商圏の取り分が、店の規模に対して足りない（食い合っている）
 *   ≈ 1  規模相応の商圏
 *   > 1  商圏に余裕がある
 */
export function gap(demand, supply) {
  if (demand.perStore == null || !(supply.perStore > 0)) return null;
  return demand.perStore / supply.perStore;
}

// ---------------------------------------------------------------------------
// 推定月商レンジ
//
// **供給側だけを水準の錨にする。** 需要側は水準ではなくギャップとして別に見せる。
//
// 需要側と供給側を両端に取る作りにすると、繁華街のように両者が10倍違う立地で
// 「39万円〜660万円」のような幅だけ広くて何も言っていないレンジが出る。
// 供給側は「実在する従業者数 × 全国の従業者1人あたり売上」で、局所の店舗規模を
// 直接反映する測りやすい量なので、こちらを水準に使う。
//
// 点推定は出さない。メッシュ統計から言えるのは「この立地・この業種の平均像」で
// あって特定の店ではないから、幅で出すのが実態に合う。
// spread は業種内の店舗間ばらつきの代理で、較正データが無いので仮置き。
// ---------------------------------------------------------------------------

export function monthlyRange(supply, spread) {
  if (supply.perStore == null || !(supply.perStore > 0)) return null;
  return {
    // 中心値は公表統計から導出できる。幅だけが仮置きの spread に依存する。
    // 印を分けておかないと、全部が仮置きに見えて強弱の区別が潰れる。
    centerMonthly: supply.perStore / 12,
    centerBasis: supply.basis,
    lowMonthly: (supply.perStore * (1 - spread.value)) / 12,
    highMonthly: (supply.perStore * (1 + spread.value)) / 12,
    basis: weakest(supply.basis, spread.basis),
  };
}

// ---------------------------------------------------------------------------
// 生存率と余命
//
// ベースライン年間廃業率 h0 は業種別の公表統計。そこに需給ギャップによる補正を
// かける。補正の弾力性 beta には較正データ（立地別の廃業パネル）が無いため
// **仮置き**であり、これが余命の表示全体を仮置きに落とす。
//
//   h = h0 × gap^(-beta)     gap<1（食い合い）で廃業率が上がる
//
// h は [0,1) にクランプする。指数を素で使うと極端な立地で1を超えるため。
// ---------------------------------------------------------------------------

export const MAX_HAZARD = 0.6;

export function hazard(baseRate, g, beta) {
  if (g == null || !(g > 0)) {
    return { rate: baseRate.value, basis: baseRate.basis, adjusted: false };
  }
  const raw = baseRate.value * Math.pow(g, -beta.value);
  return {
    rate: Math.min(raw, MAX_HAZARD),
    basis: weakest(baseRate.basis, beta.basis),
    adjusted: true,
  };
}

/** n年後に事業所が存続している確率 */
export function survival(h, years) {
  return Math.pow(1 - h.rate, years);
}

/**
 * 半減期としての「余命」。生存確率が50%を切るまでの年数。
 * これは**その立地でその業種を始めた事業所の半数が退出するまでの推定年数**であって、
 * 実在する特定の店の残り時間ではない。
 */
export function medianLife(h) {
  if (!(h.rate > 0)) return Infinity;
  if (h.rate >= 1) return 0;
  return Math.log(0.5) / Math.log(1 - h.rate);
}

// ---------------------------------------------------------------------------
// まとめ
// ---------------------------------------------------------------------------

/**
 * circle = { pop, hh, daytimePop, est, emp }  円内の集計値
 * unit   = 当該業種の原単位一式（units.json の1エントリ）
 *
 * 円内に同業事業所が無い場合、需要側の1店あたりも需給ギャップも定義できないので
 * 売上・余命は null になり、UI はその旨を出す（0軒を「無限に有望」と読ませない）。
 */
export function diagnose(circle, unit) {
  const demand = demandSide(circle, circle.est, unit);
  const supply = supplySide(circle, circle.est, circle.emp, unit);
  const g = gap(demand, supply);
  const h = hazard(unit.exitRate, g, unit.beta);
  const range = monthlyRange(supply, unit.spread);

  return {
    est: circle.est,
    // 実際に立ててそうな額（局所の店舗規模ベース）
    range,
    // この商圏が1店に配れる額。range と並べたときの差が「食い合い」の実体。
    demandPerStore: demand.perStore,
    demand,
    supply,
    gap: g,
    hazard: h,
    survival3: survival(h, 3),
    medianLife: medianLife(h),
    // 表示全体の印。余命まで含めると仮置きに落ちるので、UI は
    // 「推定月商の印」と「余命の印」を分けて出すこと。
    rangeBasis: range ? range.basis : null,
    lifeBasis: h.basis,
  };
}
