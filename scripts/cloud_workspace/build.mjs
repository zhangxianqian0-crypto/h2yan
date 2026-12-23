import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createRequire } from "node:module";
const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, "../../frontend"),
  require = createRequire(root + "/package.json");
const { build } = await import(require.resolve("vite"));
const base = path.resolve(here, "../../data/cloud-workspace");
const entry = path.join(base, "ui");
fs.mkdirSync(entry, { recursive: true, mode: 0o700 });
if (!fs.existsSync(entry + "/node_modules"))
  fs.symlinkSync(root + "/node_modules", entry + "/node_modules", "dir");
const sharp = require("sharp");
const bg = await sharp(root + "/public/hydrogen.png")
  .resize(1040)
  .webp({ quality: 84 })
  .toBuffer();
const icon =
  "data:image/svg+xml;base64," +
  fs.readFileSync(root + "/public/hydrogen-h.svg").toString("base64");
const campus = fs.readFileSync(root + "/public/green-hydrogen.webp");
const replacements = [
  [
    "url(/green-hydrogen.webp)",
    "url(data:image/webp;base64," + campus.toString("base64") + ")",
  ],
  [
    'item.writing === "内容生成中"',
    '(item.writing?.startsWith("已完成 ") || item.writing === "内容生成中")',
  ],
  ['"h2-auth"', '"h2yan-work-auth"'],
  ["location.replace(", "cloudReplace("],
  ["window.cloudReplace(", "cloudReplace("],
  ['window.history.replaceState(null, "", ', "cloudHistory("],
  ["location.search", "cloudRoute().search"],
  ["location.pathname", "cloudRoute().pathname"],
  ["location.hash", "cloudRoute().hash"],
  [
    "url(/hydrogen.png)",
    "url(data:image/webp;base64," + bg.toString("base64") + ")",
  ],
  ['"/hydrogen-h.svg"', JSON.stringify(icon)],
];
for (const name of ["lib", "components", "app/reports", "app/login", "app"]) {
  const dir = root + "/" + name;
  fs.mkdirSync(entry + "/" + name, { recursive: true });
  for (const f of fs.readdirSync(dir)) {
    if (!/\.(tsx?|css)$/.test(f)) continue;
    let source = fs.readFileSync(dir + "/" + f, "utf8");
    source = source.replaceAll("腾讯云上海", "工作台服务器");
    for (const [a, b] of replacements) source = source.replaceAll(a, b);
    if (f === "api.ts") {
      source = source.replace(
        "export const Summary = z.object({",
        "export const Summary = z.object({ sequence: z.number().optional(),",
      );
      source = source.replace('fetch("/api/v1" + path,', "cloudRequest(path,");
      const start = source.indexOf("  if (!response.body)"),
        end = source.indexOf("export function uploadFile");
      if (start < 0 || end <= start) throw Error("generate signature changed");
      source =
        source.slice(0, start) +
        "  return Detail.parse(await response.json());\n}\n" +
        source.slice(end);
      source = 'import {cloudRequest} from "@/transport";\n' + source;
    }
    if (name === "app/reports" && f === "page.tsx") {
      source =
        'import {Remove} from "@/transport";\n' +
        source.replace(
          '<div className="row-actions">',
          '<div className="row-actions"><Remove item={item} />',
        );
      if (!source.includes("<Remove item")) throw Error("missing remove");
    }
    if (/cloudRoute|cloudReplace|cloudHistory/.test(source))
      source =
        'import {cloudRoute,cloudReplace,cloudHistory} from "@/nav";\n' +
        source;
    fs.writeFileSync(entry + "/" + name + "/" + f, source);
  }
}
for (const file of ["nav.tsx", "transport.tsx", "main.tsx"])
  fs.copyFileSync(path.join(here, file), entry + "/" + file);
await build({
  root: entry,
  configFile: false,
  publicDir: false,
  define: {
    "process.env.NEXT_PUBLIC_INTERNAL_TEXT": '"1"',
    "process.env.NEXT_PUBLIC_CLOUD_WORKSPACE": '"1"',
  },
  resolve: {
    alias: {
      "next/navigation": entry + "/nav.tsx",
      "next/image": entry + "/nav.tsx",
      "@": entry,
    },
  },
  css: {
    postcss: { plugins: [require("@tailwindcss/postcss")({ base: entry })] },
  },
  build: {
    target: "es2022",
    outDir: base + "/dist",
    emptyOutDir: true,
    sourcemap: false,
    rollupOptions: {
      input: entry + "/main.tsx",
      output: { entryFileNames: "app.js", assetFileNames: "app.[ext]" },
    },
  },
});
