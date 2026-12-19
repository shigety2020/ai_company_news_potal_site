import CopyrightYear from "./CopyrightYear";
import { FooterConsultButton } from "./ConsultCta";
import { mangaFeature } from "../lib/mangaFeature";

const FOOTER_LINKS = [
  { href: "https://x.com/ai_talent_dev", label: "運営者について" },
  { href: "https://forms.gle/NVbmhuNRRy4SsyrF8", label: "お問い合わせ" },
] as const;
const FOOTER_LINKS_AFTER = [{ href: mangaFeature.current.workUrl, label: "マンガ" }] as const;

function FooterLink({ href, label }: { href: string; label: string }) {
  return (
    <li className="site-footer-item">
      <a className="site-footer-link" href={href} target="_blank" rel="noopener noreferrer">
        {label}
        <span className="site-footer-ext" aria-hidden="true">
          ↗
        </span>
        <span className="sr-only">（新しいタブで開きます）</span>
      </a>
    </li>
  );
}

export default function SiteFooter() {
  return (
    <footer className="site-footer">
      <div className="site-footer-inner">
        <nav className="site-footer-nav" aria-label="関連リンク">
          <ul className="site-footer-list">
            {FOOTER_LINKS.map((link) => (
              <FooterLink key={link.href} {...link} />
            ))}
            <li className="site-footer-item">
              <FooterConsultButton />
            </li>
            {FOOTER_LINKS_AFTER.map((link) => (
              <FooterLink key={link.href} {...link} />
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
