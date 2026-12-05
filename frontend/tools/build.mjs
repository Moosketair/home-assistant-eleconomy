import { build } from "esbuild";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { createHash } from "node:crypto";
import { fileURLToPath } from "node:url";
import { brand } from "./brand.mjs";

const root = new URL("../", import.meta.url);
const target = new URL("../custom_components/eleconomy/ui/", root);
await mkdir(target, { recursive: true });
const result = await build({
  absWorkingDir: fileURLToPath(root),
  entryPoints: ["src/index.ts"],
  bundle: true,
  minify: true,
  format: "esm",
  target: "es2022",
  legalComments: "eof",
  write: false,
});
const data = result.outputFiles[0].contents;
const litLicense = (await readFile(new URL("node_modules/lit/LICENSE",root),"utf8")).trim();
const htmlLicense = (await readFile(new URL("node_modules/lit-html/LICENSE",root),"utf8")).trim();
const artifacts = {
  ...brand,
  "eleconomy.js": data,
  "version.json": JSON.stringify({ version: createHash("sha256").update(data).digest("hex").slice(0, 16) }) + "\n",
  "THIRD-PARTY-NOTICES.txt": `Lit, LitElement, @lit/reactive-element\n\n${litLicense}\n\nlit-html\n\n${htmlLicense}\n`,
};
for (const [file, value] of Object.entries(artifacts)) {
  const path = new URL(file, target);
  if (process.argv.includes("--check")) {
    if (!Buffer.from(value).equals(await readFile(path))) throw Error(`Artefact obsolète : ${file}`);
  } else {
    await writeFile(path, value);
  }
}
