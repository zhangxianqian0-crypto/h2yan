import "./assistant.css";
import "./globals.css";
import "./writing.css";
import "./library.css";
import "./team.css";
import "./workbench.css";
export const metadata = {
  icons: {
    icon: { url: "/hydrogen-h.svg", type: "image/svg+xml", sizes: "any" },
  },
  title: "氢研 · 氢能项目可行性研究",
  description: "编写、审阅和导出氢能项目可研报告",
};
export default function Root({ children }: { children: React.ReactNode }) {
  return (
    <html lang="zh-CN">
      <body>{children}</body>
    </html>
  );
}
