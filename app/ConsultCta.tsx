/** #18 相談 CTA：相談ボタンの飛び先は、決まるまで AI人材育成協会の LP。 */
export const CONSULT_URL = "https://ai-talent-development.org/lp/";
/** #18 「運営者について ›」の飛び先。 */
export const OWNER_X_URL = "https://x.com/ai_talent_dev";

/** ヘッダー右上の相談ボタン（PC「業務整理・AI導入を相談 ↗」／SP「相談する」）。 */
export function HeaderConsultButton() {
  return (
    <a className="masthead-cta" href={CONSULT_URL} target="_blank" rel="noopener noreferrer">
      <span className="lbl-pc">業務整理・AI導入を相談</span>
      <span className="lbl-sp">相談する</span>
      <span className="ext" aria-hidden="true">↗</span>
      <span className="sr-only">（新しいタブで開きます）</span>
    </a>
  );
}

/** TOP の記事一覧の下・フッターの上に置く、運営者紹介を兼ねた相談の箱。 */
export function ConsultBox() {
  return (
    <div className="consult-wrap">
      <section className="consult-box" aria-labelledby="consult-box-title">
        <div className="consult-box-text">
          <h2 className="consult-box-title" id="consult-box-title">
            このサイトも、AI社員チームで毎日運営しています
          </h2>
          <p className="consult-box-lead">
            中小企業向けに、業務の整理からAI研修、スクラム型AIエージェント（AI社員）の構築・導入支援まで行っています。「何から始めればいいか分からない」段階からでもご相談いただけます。
          </p>
        </div>
        <div className="consult-box-actions">
          <a className="consult-box-btn" href={CONSULT_URL} target="_blank" rel="noopener noreferrer">
            無料で相談する
            <span className="ext" aria-hidden="true">↗</span>
            <span className="sr-only">（新しいタブで開きます）</span>
          </a>
          <a className="consult-owner" href={OWNER_X_URL} target="_blank" rel="noopener noreferrer">
            運営者について ›<span className="sr-only">（新しいタブで開きます）</span>
          </a>
        </div>
      </section>
    </div>
  );
}
