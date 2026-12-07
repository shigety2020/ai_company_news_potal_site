import CopyrightYear from "./CopyrightYear";
import { mangaFeature } from "../lib/mangaFeature";

const FOOTER_LINKS = [
  { href: "https://x.com/ai_talent_dev", label: "運営者について" },
  { href: "https://forms.gle/NVbmhuNRRy4SsyrF8", label: "お問い合わせ" },
  { href: "https://ai-talent-development.org/lp/", label: "相談窓口" },
  { href: mangaFeature.current.workUrl, label: "マンガ" },
] as const;

export default function SiteFooter() {
  return (
    <footer className="site-footer">
      <div className="site-footer-inner">
        <nav className="site-footer-nav" aria-label="関連リンク">
          <ul className="site-footer-list">
            {FOOTER_LINKS.map((link) => (
              <li key={link.href} className="site-footer-item">
                <a
                  className="site-footer-link"
                  href={link.href}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  {link.label}
                  <span className="site-footer-ext" aria-hidden="true">
                    ↗
                  </span>
                  <span className="sr-only">（新しいタブで開きます）</span>
                </a>
              </li>
            ))}
          </ul>
        </nav>
        <p className="site-footer-copy">
          © <CopyrightYear /> Shigety AI Lab
        </p>
      </div>
    </footer>
  );
}
