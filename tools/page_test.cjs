/* Tests of the window page in Chromium, with the example backend:

       python tools/build_test_page.py && node tools/page_test.cjs [part of a test name]

   It needs Playwright (npm install playwright). Each test gets a new page. A test changes answers of the example backend to make a
   problem: a slow answer, a failure, another window. A console error or a sideways scroll makes each test fail. */
"use strict";

const assert = require("node:assert/strict");
const path = require("node:path");
const { chromium } = require("playwright");

const PAGE = "file://" + path.resolve(__dirname, "..", "dist", "SongToMIDI-window-test.html");
const tests = {};
const VIEW = (name) => `[data-view=${name}]:not([hidden]):not(.leaving)`;
const text = (p, id) => p.locator(id).innerText();

/* Changes functions of the example backend: patch(p, "start", "async () => { ... }"). `old` is the function before. */
const patch = (p, name, code) => p.evaluate(([n, c]) => {
  const x = window.SONGTOMIDI_EXAMPLE, old = x[n].bind(x);
  window.calls = window.calls || {};
  const now = new Function("old", "return " + c)(old);
  x[n] = (...a) => { (window.calls[n] = window.calls[n] || []).push(JSON.parse(JSON.stringify(a))); return now(...a); };
}, [name, code]);
const calls = (p, name) => p.evaluate((n) => (window.calls[n] || []).length, name);

async function openPast(p, title = "Africa") {
  await p.click("#history-btn");
  await p.locator(".past", { hasText: title }).getByRole("button", { name: "Open" }).click();
  await p.waitForFunction(() => !document.querySelector("#history").open);
}
async function openStyle(p) {
  await openPast(p);
  await p.click("#to-yamaha");
  await p.waitForSelector(VIEW("yamaha"));
}
async function choose(p, words = "wonderwall") {
  await p.fill("#q", words);
  await p.click(".result >> nth=0");
  await p.waitForSelector("#quality .choice");
}
const drawn = (p, selector) => p.$$eval(selector, (all) => all.map((c) => c.width > 0 && c.getContext("2d").getImageData(0, 0, c.width, c.height).data.some((x) => x > 0)));

tests["a song goes from the search to the saved file"] = async (p) => {
  await p.clock.install();
  await p.fill("#q", "dreams");
  await p.clock.runFor(1500);
  await p.click(".result >> nth=0");
  await p.clock.runFor(1500);
  assert.equal(await text(p, "#set-title"), "Dreams");
  await p.click("#make");
  await p.clock.runFor(1000);
  await p.waitForSelector(VIEW("making"));
  assert.equal(await text(p, "#run-title"), "Dreams");
  for (let i = 0; i < 60 && !(await p.locator(VIEW("done")).count()); i++) await p.clock.runFor(1000);
  assert.match(await text(p, "#done-file"), /^Dreams - Fleetwood Mac\.mid$/);
  await p.clock.runFor(1000);
  assert.equal(await p.locator("#final-lanes .lane").count(), 7);
  assert.ok((await drawn(p, "#final-lanes .roll")).every(Boolean), "a lane without its notes");
  assert.ok((await drawn(p, "#offer-keys canvas")).every(Boolean), "a button without its picture");
  assert.match(await text(p, "#removed-summary"), /^Left out: 73 notes$/);
};

tests["the Quality view of a song from the history"] = async (p) => {
  await openPast(p, "Take It Easy");
  await p.click('.step[data-step="quality"]');
  await p.waitForSelector("#quality .choice");
  assert.equal(await text(p, "#set-title"), "Take It Easy");
  assert.equal(await p.locator("#make").isEnabled(), true);
  assert.equal(await p.locator("#quality .choice").count(), 4);
};

tests["a start that waits for the downloader ends when the user goes away"] = async (p) => {
  await p.clock.install();
  await p.fill("#q", "wonderwall");
  await p.clock.runFor(1500);
  await p.click(".result >> nth=0");
  await p.clock.runFor(1500);
  await patch(p, "start", '() => Promise.reject(Object.assign(new Error("SongToMIDI is updating."), { hint: "", code: "downloader" }))');
  await p.click("#make");
  await p.clock.runFor(100);
  assert.match(await text(p, "#make-note"), /starts by itself/);
  await p.clock.runFor(5100);
  assert.equal(await calls(p, "start"), 2, "it asks again by itself");
  await p.click('.step[data-step="song"]');
  await p.clock.runFor(12000);
  assert.equal(await calls(p, "start"), 2);
  assert.equal(await p.locator(VIEW("song")).count(), 1);
};

tests["a button that is off does not change under the pointer"] = async (p) => {
  await patch(p, "options", "() => new Promise(() => {})");
  await p.fill("#q", "wonderwall");
  await p.click(".result >> nth=0");
  await p.waitForSelector(VIEW("quality"));
  await p.mouse.move(5, 5);
  const fill = () => p.$eval("#make", (b) => getComputedStyle(b).backgroundColor), before = await fill();
  await p.hover("#make", { force: true });
  await p.waitForTimeout(250);
  assert.equal(await fill(), before);
};

tests["the search says nothing after the choice"] = async (p) => {
  await patch(p, "search", "() => new Promise(() => {})");
  await p.fill("#q", "wonderwall");
  await p.waitForFunction(() => document.querySelector("#search-message").textContent === "Searching…");
  await p.click(".result >> nth=0");
  await p.waitForSelector("#quality .choice");
  assert.equal(await p.$eval("#search-message", (m) => m.textContent), "");
};

tests["Listen goes on when the full list replaces the quick one"] = async (p) => {
  await patch(p, "search", "async (...a) => { await new Promise((r) => { window.goOn = r; }); return old(...a); }");
  await p.fill("#q", "wonderwall");
  await p.click(".listen >> nth=0");
  await p.waitForSelector('.listen[data-state="playing"]');
  await p.evaluate(() => window.goOn());
  await p.waitForFunction(() => /\d/.test(document.querySelector(".result-len").textContent) && document.querySelector(".result-len").dataset.length);
  assert.equal(await p.locator('.listen[data-state="playing"]').count(), 1);
};

tests["a graphics card or repair problem shows where the user is"] = async (p) => {
  await patch(p, "checkUpdate", '() => old().then((u) => ({ ...u, canInstall: true }))');
  await patch(p, "options", '(id) => old(id).then((o) => ({ ...o, hardware: { note: "SongToMIDI does not use your graphics card.", action: "gpu" } }))');
  await p.click("#settings-btn");
  await p.click("#update-btn");
  await p.waitForFunction(() => document.querySelector("#update-line").textContent.includes("newest"));
  await p.click("#settings-close");
  await p.waitForFunction(() => !document.querySelector("#settings").open);
  await choose(p);
  await p.getByRole("button", { name: "Use graphics card" }).click();
  await p.waitForFunction(() => document.querySelector("#settings").open);
  assert.match(await text(p, "#update-line"), /cannot repair/);
  assert.equal(await p.getByRole("button", { name: "Use graphics card", includeHidden: true }).isEnabled(), true);
};

tests["the score sheet without its notation part, and from another view"] = async (p) => {
  await openStyle(p);
  const turn = async () => {
    await p.click("#settings-btn");
    await p.locator("#score-on").click();
    await p.click("#settings-close");
    await p.waitForFunction(() => !document.querySelector("#settings").open);
  };
  await turn();
  await p.click('.step[data-step="making"]');
  await p.waitForSelector("#score:not([hidden]) svg");
  assert.match(await p.locator("#files").innerText(), /\.musicxml/);
  await p.evaluate(() => { window.Vex = undefined; });
  await turn();
  await turn();
  await p.waitForFunction(() => /did not load/.test(document.querySelector("#sheet-systems").textContent));
  await turn();
  assert.equal(await p.locator("#score").isHidden(), true);
};

tests["the recording and the style do not mix"] = async (p) => {
  await openStyle(p);
  await patch(p, "yamahaPiece", "(...a) => new Promise((r) => { setTimeout(() => r(old(...a)), 500); })");
  await patch(p, "yamahaSound", "(...a) => old(...a)");
  await p.click('[data-piece="Main A"]');
  await p.check("#yam-hear-song");
  await p.waitForSelector('.key[data-plays][data-piece="Main A"]');
  // The example backend makes each piece of the style with yamahaSound too, but the singer is only in the recording
  assert.ok(await p.evaluate(() => window.calls.yamahaSound.some((x) => x[0] === "vocals")), "the recording plays");
};

tests["a change counts for the piece that waits"] = async (p) => {
  await openStyle(p);
  await p.click('[data-piece="Main A"]');
  await p.waitForSelector('.key[data-plays][data-piece="Main A"]');
  await patch(p, "yamahaPiece", "(...a) => old(...a)");
  await p.click('[data-piece="Ending 1"]');
  await p.locator("[data-inst]:not(:checked) >> nth=0").click();
  await p.waitForSelector('.key[data-plays][data-piece="Ending 1"]', { timeout: 15000 });
  const sent = await p.evaluate(() => window.calls.yamahaPiece.filter((a) => a[1] === "Ending 1").map((a) => Object.values(a[0].parts).filter(Boolean).length));
  assert.equal(sent.pop(), await p.locator("[data-inst]:checked").count());
  assert.equal(await p.locator('.key[data-waits]').count(), 0);
};

tests["a file chosen late does not replace an opened song"] = async (p) => {
  await patch(p, "pickFile", "() => new Promise((r) => { window.goOn = () => r(old()); })");
  await p.click("#open-file");
  await openPast(p);
  await p.evaluate(() => window.goOn());
  await p.waitForTimeout(500);
  assert.equal(await p.locator(VIEW("done")).count(), 1);
  assert.match(await text(p, "#done-file"), /^Africa/);
};

tests["the pictures of the Saved view are there after the style page"] = async (p) => {
  await openStyle(p);
  await p.waitForTimeout(400);                               // the style is kept with the song
  await openPast(p);                                         // opens on its style page: the Saved view did not show
  await p.waitForSelector(VIEW("yamaha"));
  await p.click("#settings-btn");
  await p.locator('input[name="theme"][value="dark"]').check();
  await p.click("#settings-close");
  await p.waitForFunction(() => !document.querySelector("#settings").open);
  await p.click('.step[data-step="making"]');
  await p.waitForTimeout(400);
  const all = await drawn(p, "#offer-keys canvas");
  assert.ok(all.length >= 5 && all.every(Boolean));
};

tests["the song opened last shows, also when its answer comes first"] = async (p) => {
  await patch(p, "yamaha", "() => { const wait = window.slow; window.slow = 0; return old().then((x) => new Promise((r) => { setTimeout(() => r(x), wait); })); }");
  await p.evaluate(() => { window.slow = 1200; });
  await openPast(p, "Africa");
  await openPast(p, "Take It Easy");
  await p.click("#to-yamaha");
  await p.waitForSelector(VIEW("yamaha"));
  await p.waitForTimeout(1300);
  assert.equal(await text(p, "#yam-h"), "Take It Easy");
  assert.equal(await p.locator(VIEW("yamaha")).count(), 1);
};

tests["two instruments in one part, and then not"] = async (p) => {
  await openStyle(p);
  await p.click("summary:has-text('Sounds, volumes and key')");
  const parts = p.locator("#yam-tracks select"), was = await parts.nth(2).inputValue();
  await parts.nth(2).selectOption(await parts.nth(1).inputValue());
  assert.match(await text(p, "#yam-shared"), /are both in/);
  await parts.nth(2).selectOption(was);
  assert.equal(await p.$eval("#yam-shared", (x) => x.textContent), "");
};

tests["another window takes over"] = async (p) => {
  await openStyle(p);
  await p.click('[data-piece="Main A"]');
  await p.waitForSelector('.key[data-plays]');
  await p.click("#settings-btn");
  await patch(p, "ping", "async () => ({ ok: true, current: false })");
  await p.waitForSelector("#closed:not([hidden])", { timeout: 25000 });
  assert.equal(await p.locator('.key[data-plays]').count(), 0);
  assert.equal(await p.$eval("main", (m) => m.inert), true);
  assert.equal(await p.locator("dialog[open]").count(), 0);
};

tests["a failed run stays behind"] = async (p) => {
  await p.clock.install();
  await p.fill("#q", "fail");
  await p.clock.runFor(2500);
  await p.click(".result >> nth=0");
  await p.clock.runFor(1500);
  await p.click("#make");
  await patch(p, "run", '(...a) => window.lost-- > 0 ? Promise.reject(Object.assign(new Error("No answer."), { hint: "", gone: true })) : old(...a)');
  await p.evaluate(() => { window.lost = 4; });
  await p.clock.runFor(4000);
  assert.match(await text(p, "#now-note-wait"), /does not answer/);
  await p.clock.runFor(9000);
  assert.equal(await text(p, "#problem-title"), "Download failed");
  assert.equal(await p.$eval("#now-note-wait", (x) => x.textContent), "");
  await p.click('.step[data-step="song"]');
  await p.clock.runFor(1000);
  assert.equal(await p.locator('.step[data-step="making"]').isDisabled(), true);
};

tests["a question about a run closes with the run"] = async (p) => {
  await p.clock.install();
  await p.fill("#q", "fail");
  await p.clock.runFor(2500);
  await p.click(".result >> nth=0");
  await p.clock.runFor(1500);
  await p.click("#make");
  await p.clock.runFor(600);
  await p.evaluate(() => window.SongToMIDIAskClose());
  assert.equal(await p.$eval("#close-dialog", (d) => d.open), true);
  await p.clock.runFor(5000);
  assert.equal(await p.$eval("#close-dialog", (d) => d.open), false);
};

tests["a sound from the full list shows as chosen"] = async (p) => {
  await p.click("#settings-btn");
  await p.selectOption("#set-keyboard", "PSR-SX720");
  await p.click("#settings-close");
  await p.waitForFunction(() => !document.querySelector("#settings").open);
  await openStyle(p);
  await p.click("summary:has-text('Sounds, volumes and key')");
  await p.click(".yam-sound >> nth=1");
  await p.waitForSelector("#yam-all .pick");
  await p.selectOption("#yam-all-group", { index: 3 });
  const row = p.locator("#yam-all .pick >> nth=6"), name = await row.locator(".pick-name").innerText();
  await row.locator("input").check();
  await p.click("#yam-pick-close");
  await p.waitForFunction(() => !document.querySelector("#yam-pick").open);
  assert.equal(await p.locator(".yam-sound >> nth=1").innerText(), name);
  await p.click(".yam-sound >> nth=1");
  await p.waitForSelector("#yam-all .pick");
  assert.equal(await p.locator("#yam-pick input:checked").count(), 1);
  assert.equal(await p.locator("#yam-pick .pick:has(input:checked) .pick-name").innerText(), name);
};

tests["only the user's own choice of a sound is kept"] = async (p) => {
  await p.click("#settings-btn");
  await p.selectOption("#set-keyboard", "PSR-SX720");
  await p.click("#settings-close");
  await p.waitForFunction(() => !document.querySelector("#settings").open);
  await openStyle(p);
  await patch(p, "yamahaSave", "(c) => old(c)");
  await p.click("summary:has-text('Sounds, volumes and key')");
  await p.click(".yam-sound >> nth=2");
  await p.waitForSelector("#yam-all .pick");
  await p.selectOption("#yam-all-group", { label: "E.Guitar" });
  const row = p.locator("#yam-all .pick", { hasText: "50sVintageAmp" }).first();
  await row.locator("input").check();
  await p.click("#yam-pick-close");
  await p.click("#yam-save");
  await p.waitForFunction(() => (window.calls.yamahaSave || []).length === 1);
  assert.deepEqual(await p.evaluate(() => Object.values(window.calls.yamahaSave[0][0].chosen)), ["8/41/4"]);
  await p.waitForTimeout(400);                                   // the choice is there again when the song opens again
  await p.click("#to-keyboard-close");
  await p.waitForFunction(() => !document.querySelector("#to-keyboard").open);
  await openPast(p, "Take It Easy");
  await p.waitForSelector(VIEW("done"));
  await openPast(p);
  await p.waitForSelector(VIEW("yamaha"));                       // it had a style: the style page opens at once
  assert.equal(await p.locator(".yam-sound >> nth=2").innerText(), "50sVintageAmp");
};

tests["the chords come from the song or from the left hand"] = async (p) => {
  await openPast(p);
  await p.selectOption("#offer-keyboard", "PSR-SX720");
  await p.waitForSelector("#offer-way:not([hidden])");
  await p.click("#to-yamaha");
  await p.waitForSelector(VIEW("yamaha"));
  await patch(p, "yamahaSave", "(c) => old(c)");
  assert.ok(await p.isChecked("#yam-chords-song"));
  assert.match(await text(p, "#yam-now"), /^A, .*Hold any chord with your left hand\.$/);
  await p.check("#yam-chords-hand");                             // the file had no other change: it is saved again at once
  await p.waitForFunction(() => (window.calls.yamahaSave || []).length === 1);
  assert.equal(await p.evaluate(() => window.calls.yamahaSave[0][0].follow), true);
  await p.waitForFunction(() => document.querySelector("#yam-note").textContent === "");
  assert.match(await text(p, "#yam-now"), /Play the chords of the song with your left hand\.$/);
  await p.click('[data-piece="Intro 1"]');
  assert.match(await text(p, "#yam-now"), /Hold [A-G]\S* with your left hand\.$/);
  await p.click("#yam-steps");                                   // the second way: a file for Yamaha's app
  await p.waitForSelector("#to-keyboard[open]");
  assert.match(await text(p, "#to-keyboard-hold"), /play the chords/);
  await p.click("summary:has-text('Use Yamaha')");
  await p.click("#yam-app-file");
  await p.waitForFunction(() => /^Saved: .*\(Yamaha\)\.mid$/.test(document.querySelector("#to-keyboard-note").textContent));
  await p.click("#to-keyboard-close");
  await p.waitForTimeout(400);                                   // the choice stays with the song
  await openPast(p, "Take It Easy");
  await openPast(p);
  await p.waitForSelector(VIEW("yamaha"));
  assert.ok(await p.isChecked("#yam-chords-hand"));
};

tests["the last keyboard of two quick changes counts, also from the Saved view"] = async (p) => {
  await openPast(p);
  await p.waitForTimeout(200);
  await patch(p, "yamaha", "() => { const wait = window.slow; window.slow = 0; return old().then((x) => new Promise((r) => { setTimeout(() => r(x), wait); })); }");
  await p.evaluate(() => { window.slow = 600; });
  await p.click("#settings-btn");
  await p.selectOption("#set-keyboard", "PSR-SX720");
  await p.waitForFunction(() => (window.calls.yamaha || []).length === 1);
  await p.selectOption("#set-keyboard", "Genos2");
  await p.waitForTimeout(900);
  await p.click("#settings-close");
  await p.waitForFunction(() => !document.querySelector("#settings").open);
  assert.equal(await p.locator("#step-style").isHidden(), true, "no style was made yet");
  await p.click("#to-yamaha");
  await p.waitForSelector(VIEW("yamaha"));
  assert.equal(await p.locator("#yam-keyboard").inputValue(), "Genos2");
};

tests["the style file is there without a question"] = async (p) => {
  const setKeyboard = async (name) => {
    await p.click("#settings-btn");
    await p.selectOption("#set-keyboard", name);
    await p.click("#settings-close");
    await p.waitForFunction(() => !document.querySelector("#settings").open);
  };
  await openPast(p);
  await p.waitForTimeout(200);
  assert.equal(await p.locator("#offer-way").isHidden(), true, "no keyboard was chosen yet");
  await p.selectOption("#offer-keyboard", "PSR-SX720");          // now SongToMIDI knows the keyboard: it saves the file
  await p.waitForSelector("#offer-way:not([hidden])");
  assert.equal(await text(p, "#offer-saved"), "The style file for the PSR-SX720 is saved.");
  assert.match(await text(p, "#files"), /\.sty/);
  await p.click("#offer-way");
  await p.waitForSelector("#to-keyboard[open]");
  assert.match(await text(p, "#yam-file"), /\.sty$/);
  await p.click("#to-keyboard-close");
  await p.waitForFunction(() => !document.querySelector("#to-keyboard").open && document.activeElement.id === "offer-way");
  await setKeyboard("Genos2");                                   // the same file with the sounds of the other keyboard
  await p.waitForFunction(() => document.querySelector("#offer-saved").textContent.includes("Genos2"));
  await p.click("#to-yamaha");                                   // the same on the style page, and the Saved view knows it
  await p.waitForSelector(VIEW("yamaha"));
  await p.selectOption("#yam-keyboard", "PSR-SX920");
  await p.waitForFunction(() => document.querySelector("#offer-saved").textContent.includes("PSR-SX920"));
  assert.equal(await text(p, "#yam-note"), "");
  await p.click("[data-step=making]");
  await p.waitForSelector(VIEW("done"));
  await p.click("#to-yamaha");
  await p.waitForSelector(VIEW("yamaha"));
  await p.click("summary:has-text('Sounds, volumes and key')");
  await p.selectOption("#yam-key", { index: 1 });
  assert.equal(await text(p, "#yam-note"), "Changed after the last save.");
  await p.click("#yam-save");
  await p.waitForSelector("#to-keyboard[open]");
  await p.click("#to-keyboard-close");
  await p.waitForFunction(() => !document.querySelector("#to-keyboard").open && document.activeElement.id === "yam-save");
  await p.click("#yam-save");                                    // the way to the keyboard shows one time only
  await p.waitForFunction(() => document.querySelector("#yam-note").textContent === "Saved.");
  assert.equal(await p.$eval("#to-keyboard", (d) => d.open), false);
};

tests["a style file that cannot be saved"] = async (p) => {
  await openPast(p);
  await p.waitForTimeout(200);
  await patch(p, "yamahaSave", "async () => { throw Object.assign(new Error('SongToMIDI could not save the file (Permission denied).'), { hint: '' }); }");
  await p.selectOption("#offer-keyboard", "PSR-SX720");
  await p.waitForFunction(() => document.querySelector("#done-note").textContent.includes("Permission denied"));
  assert.equal(await p.locator("#offer-way").isHidden(), true);
  await p.click("#to-yamaha");
  await p.waitForSelector(VIEW("yamaha"));
  await p.click("#yam-save");
  await p.waitForFunction(() => document.querySelector("#yam-note").textContent.includes("Permission denied"));
  assert.equal(await p.$eval("#to-keyboard", (d) => d.open), false, "the way to the keyboard, but no file");
};

tests["a keyboard after I do not have one, and two quick choices"] = async (p) => {
  await p.click("#settings-btn");
  await p.selectOption("#set-keyboard", "none");
  await p.click("#settings-close");
  await p.waitForFunction(() => !document.querySelector("#settings").open);
  await openPast(p);
  assert.equal(await p.locator("#offer").isHidden(), true);
  await p.click("#settings-btn");
  await p.selectOption("#set-keyboard", "PSR-SX720");
  await p.waitForFunction(() => document.querySelector("#offer-saved").textContent.includes("PSR-SX720"));
  await p.selectOption("#set-keyboard", "Genos2");
  await p.waitForTimeout(80);                                    // the first file is written in this moment
  await p.selectOption("#set-keyboard", "PSR-SX920");
  await p.waitForFunction(() => document.querySelector("#offer-saved").textContent.includes("PSR-SX920"));
  await p.waitForTimeout(600);
  assert.match(await text(p, "#offer-saved"), /PSR-SX920/);
};

tests["an instrument that shares its part goes back to it"] = async (p) => {
  await patch(p, "yamaha", "() => old().then((x) => { const a = x.tracks.filter((t) => t.part && !t.drums); a[1].part = a[0].part; window.pair = [a[0], a[1]].map((t) => t.id); return x; })");
  await openStyle(p);
  const [first, second] = await p.evaluate(() => window.pair), part = (id) => p.locator("#yam-part-" + id).inputValue();
  await p.click("summary:has-text('Sounds, volumes and key')");
  const before = await part(first);
  assert.equal(await part(second), before);
  for (const on of [false, true]) await p.locator(`[data-inst="${second}"]`).setChecked(on, { force: true });
  assert.equal(await part(second), before);
};

tests["a volume answer does not write over the typing"] = async (p) => {
  await openStyle(p);
  await p.click("summary:has-text('Sounds, volumes and key')");
  await patch(p, "yamahaVolumes", "(...a) => new Promise((r) => { setTimeout(() => r(old(...a)), 400); })");
  const fields = p.locator("#yam-tracks input[type=number]");
  await fields.nth(0).fill("90");
  await fields.nth(1).click();
  await fields.nth(1).fill("4");
  await p.waitForTimeout(700);
  assert.equal(await fields.nth(1).inputValue(), "4");
  await fields.nth(1).press("Enter");
  await p.waitForTimeout(600);
  assert.deepEqual([await fields.nth(0).inputValue(), await fields.nth(1).inputValue()], ["90", "4"]);
};

tests["a style without letters, and the last step of a button"] = async (p) => {
  await openStyle(p);
  await p.click("#yam-edit");
  for (const x of ["A", "B", "C", "D"]) { await p.click(`[data-piece="Main ${x}"]`); await p.click("#yam-remove"); }
  await p.click("#yam-edit");
  await p.click('[data-piece="Intro 1"]');
  assert.equal(await text(p, "#yam-now"), "Intro plays one time. Hold any chord with your left hand.");
  await p.click("#yam-edit");
  await p.click('[data-piece="Intro 1"]');
  await p.focus("#yam-shorter");
  while (await p.locator("#yam-shorter").isEnabled()) await p.keyboard.press("Enter");
  assert.equal(await p.evaluate(() => document.activeElement.id), "yam-longer");
};

tests["no motion with Motion off, and times without 60 minutes"] = async (p) => {
  await p.click("#settings-btn");
  await p.locator('input[name="motion"][value="off"]').check();
  await p.click("#settings-close");
  await p.waitForFunction(() => !document.querySelector("#settings").open);
  await patch(p, "options", "(id) => old(id).then((o) => { [3580, 7190, 59.7, 5400].forEach((s, i) => { o.qualities[i].seconds = s; }); return o; })");
  await patch(p, "preview", "() => new Promise(() => {})");
  await p.fill("#q", "wonderwall");
  await p.click(".listen >> nth=0");
  assert.equal(await p.$eval(".busy", (x) => getComputedStyle(x).animationName), "none");
  await p.click(".result >> nth=0");
  await p.waitForSelector("#quality .choice");
  const times = (await p.locator(".choice-time").allInnerTexts()).map((x) => x.replace(/\u00a0/g, " "));
  assert.deepEqual(times, ["about 1 h 0 min", "about 2 h 0 min", "about 1 min", "about 1 h 30 min"]);
};

for (const [width, height] of [[320, 640], [768, 380], [1280, 720], [2560, 1440]]) {
  tests[`each view fits in ${width} x ${height}`] = async (p) => {
    await p.setViewportSize({ width, height });
    const fits = async (where) => {
      await p.waitForTimeout(350);                            // after the move from view to view
      assert.ok(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth), "sideways scroll: " + where);
    };
    await fits("song");
    await choose(p);
    await fits("quality");
    await openStyle(p);
    await fits("style");
    await p.click("#yam-edit");
    await p.click("summary:has-text('Sounds, volumes and key')");
    await fits("style, all open");
    await p.click('.step[data-step="making"]');
    await fits("saved");
  };
}

(async () => {
  const browser = await chromium.launch({ args: ["--autoplay-policy=no-user-gesture-required"] });
  const names = Object.keys(tests).filter((x) => x.includes(process.argv[2] || "")), failed = [];
  async function run(name) {
    const p = await browser.newPage({ viewport: { width: 1280, height: 720 } }), errors = [];
    p.setDefaultTimeout(9000);
    p.on("pageerror", (e) => errors.push(String(e)));
    p.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
    try {
      await p.goto(PAGE);
      await p.waitForFunction(() => /\d/.test(document.querySelector("#version").textContent));
      await tests[name](p);
      assert.deepEqual(errors, []);
      console.log("ok      " + name);
    } catch (e) {
      failed.push(name);
      console.log("FAILED  " + name + "\n        " + String(e.message).split("\n").slice(0, 12).join("\n        ") + (errors.length ? "\n        " + errors.join("\n        ") : ""));
    }
    await p.close();
  }
  const line = async () => { while (names.length) await run(names.shift()); };
  const count = names.length;
  await Promise.all([line(), line(), line(), line()]);
  await browser.close();
  console.log(`${count - failed.length} of ${count} page tests passed`);
  process.exit(failed.length ? 1 : 0);
})();
