"use client";

import { useEffect, useRef, useState } from "react";

/** LINE公式への相談導線：LINE の友だち追加リンク。 */
export const LINE_URL = "https://lin.ee/pLJSH8s";
/** 「運営者について ›」の飛び先。 */
export const OWNER_X_URL = "https://x.com/ai_talent_dev";

const OPEN_EVENT = "consult-modal:open";

/** ヘッダー・相談の箱・フッターの「相談窓口」から、共通の相談ポップアップを開く。 */
function openConsultModal(trigger: HTMLElement) {
  window.dispatchEvent(new CustomEvent<HTMLElement>(OPEN_EVENT, { detail: trigger }));
}

/** ヘッダー右上の相談ボタン「LINEで相談する」。 */
export function HeaderConsultButton() {
  return (
    <button
      type="button"
      className="masthead-cta"
      aria-haspopup="dialog"
      onClick={(e) => openConsultModal(e.currentTarget)}
    >
      LINEで相談する
    </button>
  );
}

/** 相談の箱のボタン「LINEで相談する」。 */
export function ConsultBoxButton() {
  return (
    <button
      type="button"
      className="consult-box-btn"
      aria-haspopup="dialog"
      onClick={(e) => openConsultModal(e.currentTarget)}
    >
      LINEで相談する
    </button>
  );
}

/** フッターの「相談窓口」（フッターのリンクと同じ見た目のボタン）。 */
export function FooterConsultButton() {
  return (
    <button
      type="button"
      className="site-footer-link site-footer-btn"
      aria-haspopup="dialog"
      onClick={(e) => openConsultModal(e.currentTarget)}
    >
      相談窓口
    </button>
  );
}

/** 共通の相談ポップアップ（layout に1つだけ置く）。 */
export function ConsultModal() {
  const [open, setOpen] = useState(false);
  const dialogRef = useRef<HTMLDivElement>(null);
  const closeRef = useRef<HTMLButtonElement>(null);
  const triggerRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    const onOpen = (e: Event) => {
      triggerRef.current = (e as CustomEvent<HTMLElement>).detail ?? null;
      setOpen(true);
    };
    window.addEventListener(OPEN_EVENT, onOpen);
    return () => window.removeEventListener(OPEN_EVENT, onOpen);
  }, []);

  useEffect(() => {
    if (!open) return;
    const root = document.documentElement;
    const prevOverflow = root.style.overflow;
    root.style.overflow = "hidden";
    closeRef.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        setOpen(false);
        return;
      }
      // フォーカスをポップアップの中に閉じ込める
      if (e.key === "Tab" && dialogRef.current) {
        const f = dialogRef.current.querySelectorAll<HTMLElement>("button, a[href]");
        if (f.length === 0) return;
        const first = f[0];
        const last = f[f.length - 1];
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault();
          last.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault();
          first.focus();
        }
      }
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      root.style.overflow = prevOverflow;
      triggerRef.current?.focus();
    };
  }, [open]);

  if (!open) return null;
  return (
    <div
      className="consult-modal-backdrop"
      onClick={(e) => {
        if (e.target === e.currentTarget) setOpen(false);
      }}
    >
      <div
        ref={dialogRef}
        className="consult-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="consult-modal-title"
      >
        <button
          ref={closeRef}
          type="button"
          className="consult-modal-close"
          aria-label="閉じる"
          onClick={() => setOpen(false)}
        >
          <span aria-hidden="true">×</span>
        </button>
        <h2 className="consult-modal-title" id="consult-modal-title">
          AI活用・業務改善の無料相談
        </h2>
        <p className="consult-modal-body">人手不足や日々の事務作業、AIの導入について、お気軽にご相談ください。</p>
        <p className="consult-modal-body">LINE公式に友だち登録後、「相談希望」とメッセージをお送りください。</p>
        <a className="consult-modal-line" href={LINE_URL} target="_blank" rel="noopener noreferrer">
          LINEで友だち追加する
          <span className="ext" aria-hidden="true">↗</span>
          <span className="sr-only">（新しいタブで開きます）</span>
        </a>
        <p className="consult-modal-note">登録・ご相談は無料です。</p>
      </div>
    </div>
  );
}
