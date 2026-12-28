import assert from "node:assert/strict";
import { test } from "node:test";
import { foundHtml } from "../../static/js/found.js";

test("pictures from the web: a picture of ours, and a link to the website", () => {
  assert.equal(foundHtml(null), "");
  const html = foundHtml([{ id: 7, title: 'A "red" car', url: "https://cars.example/1?a=1&b=2", site: "cars.example" }]);
  assert.match(html, /data-pic="7"/);
  assert.match(html, /href="https:\/\/cars\.example\/1\?a=1&#38;b=2" target="_blank" rel="noopener noreferrer"/);
  assert.ok(!/<img[^>]*src/.test(html), "the page never asks another website for a picture");
});

test("what a website wrote stays text", () => {
  const html = foundHtml([{ id: "1 onclick=x", title: '"><img src=x onerror=alert(1)>', url: "javascript:alert(1)", site: "<b>x</b>" }]);
  assert.ok(!html.includes("<img src") && !html.includes("javascript:") && !html.includes("<b>"));
  assert.match(html, /data-pic="NaN"/);
});
