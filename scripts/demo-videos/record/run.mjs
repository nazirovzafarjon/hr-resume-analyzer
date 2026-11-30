// Records one or more scenes: node run.mjs <scene> [<scene> ...]
// Frames go to /out/<scene>/frames, then encode.sh turns them into MP4.
import { launch, newContext, Recorder, Director, settle } from "./lib.mjs";
import { SCENES } from "./scenes.mjs";

const names = process.argv.slice(2);
if (!names.length) {
  console.log("scenes:", Object.keys(SCENES).join(", "));
  process.exit(1);
}

const browser = await launch();
try {
  for (const name of names) {
    const scene = SCENES[name];
    if (!scene) throw new Error(`unknown scene ${name}`);
    const { context, page } = await newContext(browser, scene.context || {});
    if (scene.start) await page.goto(new URL(scene.start, page.url()).href);
    await settle(page, 800);
    const director = new Director(page);
    const recorder = new Recorder(page, `/out/${name}/frames`);
    await director.cursorStart();
    if (scene.title) await director.titleCardShow(scene.title);
    await recorder.start();
    const t0 = Date.now();
    if (scene.title) await director.titleCardHide(scene.title.ms);
    await scene.run(director, page);
    const frames = await recorder.stop();
    console.log(`${name}: ${frames} frames, ${((Date.now() - t0) / 1000).toFixed(1)}s`);
    await context.close();
  }
} finally {
  await browser.close();
}
