"use strict";
// UI chrome is fixed to Simplified Chinese; only game item names switch between zh-TW and en.
let itemLang = localStorage.getItem("item_language") === "en" ? "en" : "zh-TW";

function tr(key, ...values) {
  return String(key).replace(/\{(\d+)\}/g, (_, i) => values[i]);
}

function applyItemLang() {
  document.documentElement.lang = "zh-CN";
  document
    .querySelectorAll("#itemLang button")
    .forEach(b => b.classList.toggle("active", b.dataset.itemLang === itemLang));
}

applyItemLang();
