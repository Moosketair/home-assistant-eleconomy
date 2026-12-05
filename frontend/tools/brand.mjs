// Vector reconstruction of the supplied charter. The italic wordmark is
// drawn as outlines, not shipped as a font or raster image.
export const euro = "M18 5.2A9.9 9.9 0 0 0 3.2 9.2H2a1.05 1.05 0 0 0 0 2.1h.65a9.9 9.9 0 0 0-.06 1.55H1.95a1.05 1.05 0 1 0 0 2.1h1.03a9.8 9.8 0 0 0 10.83 7.01l1.37-3.1a7.1 7.1 0 0 1-9.17-3.91h4.95a1.05 1.05 0 0 0 0-2.1h-5.4a7 7 0 0 1 .09-1.55h6.89a1.05 1.05 0 0 0 0-2.1H6.35a7.12 7.12 0 0 1 9.86-2.02Z";
export const bolt = "M21.05 2.1 12.6 13.95a.4.4 0 0 0 .32.64h4.1l-2.88 8.06c-.15.4.31.63.57.3l9.1-11.65a.4.4 0 0 0-.31-.65h-4.45l2.63-8.3c.14-.42-.36-.6-.63-.25Z";

export const elec = "M0 0h19v5H6v6h11v5H6v7h13v5H0Z M23 0h6v28h-6Z M50 20H36a5.6 5.6 0 0 0 9.6 2l3.6 3.3a11 11 0 1 1 1.1-6.5ZM36 16h9a4.5 4.5 0 0 0-9 0Z M72 12l-4 3.1a5.5 5.5 0 1 0 0 6.7l4 3.2a10.7 10.7 0 1 1 0-13Z";
export const onomy = "M94 18a10.7 10.7 0 1 1-21.4 0 10.7 10.7 0 0 1 21.4 0Zm-5.8 0a4.9 4.9 0 1 0-9.8 0 4.9 4.9 0 0 0 9.8 0Z M97 8h5.6v2.3a8 8 0 0 1 14 5.5V28h-6V17c0-5.4-7.6-5.4-7.6.1V28h-6Z M141 18a10.7 10.7 0 1 1-21.4 0 10.7 10.7 0 0 1 21.4 0Zm-5.8 0a4.9 4.9 0 1 0-9.8 0 4.9 4.9 0 0 0 9.8 0Z M144 8h5.7v2.4a7.5 7.5 0 0 1 12 .5c5.4-6.8 14.6-3.9 14.6 5.5V28h-6V17c0-5.1-6.9-5.1-6.9 0v11h-6V17c0-5.1-7.4-5.1-7.4 0v11h-6Z M178 8h6.6l5.2 12.6L195 8h6.2l-9.8 22.8c-2.4 5.6-6 7.9-12.4 6.9-38.4-6-64.4-5.8-105.4-4.1 38.8-5.8 76.2-5.5 104.1-1.6 4.6.7 7.1.1 8.5-3.4Z";
const shell = (w, h, content) => `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${w} ${h}" role="img" aria-labelledby="title"><title id="title">Eleconomy</title>${content}</svg>\n`;
const colors = (a, b) => `<path fill="${a}" d="${euro}"/><path fill="${b}" d="${bolt}"/>`;
const gradient = `<defs><linearGradient id="frame" x2="1" y2="1"><stop stop-color="#01434A"/><stop offset="1" stop-color="#061D24"/></linearGradient><linearGradient id="euro" x2="0" y2="1"><stop stop-color="#26DED1"/><stop offset=".65" stop-color="#14B8A6"/><stop offset="1" stop-color="#0B9C91"/></linearGradient><linearGradient id="bolt" x2="0" y2="1"><stop stop-color="#FFEC77"/><stop offset=".62" stop-color="#FACC15"/><stop offset="1" stop-color="#F3B605"/></linearGradient></defs>`;
const mark = colors("url(#euro)", "url(#bolt)");
const square = (bg, art) => shell(64, 64, `${gradient}<rect width="64" height="64" rx="16" fill="${bg}"/><g transform="translate(9 9) scale(1.92)">${art}</g>`);
const word = (ink) => `<g transform="translate(91 13) skewX(-11)" fill-rule="evenodd"><path fill="${ink}" d="${elec}"/><path fill="url(#euro)" d="${onomy}"/></g>`;

export const brand = {
  "eleconomy.svg": shell(308, 80, `${gradient}<rect width="308" height="80" rx="14" fill="url(#frame)"/><g transform="translate(8 6) scale(2.8)">${mark}</g><path stroke="#72949A" opacity=".65" d="M81 13v54"/>${word("#fff")}<text x="89" y="66" fill="#B7C7CA" font-family="system-ui,sans-serif" font-size="12">Suivi · Analyse · Coût · Économies</text>`),
  "eleconomy-light.svg": shell(293, 48, `${gradient}<g transform="scale(2)">${mark}</g><g transform="translate(-28 -10)">${word("#132B33")}</g>`),
  "eleconomy-dark.svg": shell(293, 48, `${gradient}<g transform="scale(2)">${mark}</g><g transform="translate(-28 -10)">${word("#F5FAFC")}</g>`),
  "icon.svg": square("url(#frame)", mark),
  "icon-light.svg": square("#F8FBFB", mark),
  "icon-oled.svg": square("#000", colors("#fff", "#fff")),
  "icon-transparent.svg": shell(24, 24, `${gradient}${mark}`),
  "icon-mono.svg": shell(24, 24, colors("currentColor", "currentColor")),
  "icon-24.svg": shell(24, 24, colors("#14B8A6", "#FACC15")),
};
