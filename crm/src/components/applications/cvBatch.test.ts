import { describe, expect, it } from "vitest";
import {
  EMPTY_VALUES,
  MAX_CV_BATCH,
  addFiles,
  nextReady,
  parseYears,
  rateLimitWait,
  sameEmailFiles,
  type CvItem,
  type CvItemStatus,
} from "./cvBatch";

const pdf = (name: string) => new File(["x"], name, { type: "application/pdf", lastModified: 1 });

function counter() {
  let id = 0;
  return () => ++id;
}

function item(id: number, status: CvItemStatus, email = ""): CvItem {
  return {
    id,
    file: pdf(`cv-${id}.pdf`),
    status,
    values: { ...EMPTY_VALUES, email },
    notify: true,
    fieldErrors: {},
  };
}

describe("addFiles", () => {
  it("queues CVs, marks refused files and ignores a file picked twice", () => {
    const cv = pdf("cv.pdf");
    const first = addFiles([], [cv, new File(["MZ"], "setup.exe")], counter());
    expect(first.items.map((entry) => [entry.id, entry.status, entry.problem])).toEqual([
      [1, "queued", undefined],
      [2, "invalid", "fileType"],
    ]);

    const again = addFiles(first.items, [cv], counter());
    expect(again.items).toHaveLength(2);
    expect(again.overflow).toBe(0);
  });

  it(`holds at most ${MAX_CV_BATCH} files and counts the rest`, () => {
    const files = Array.from({ length: MAX_CV_BATCH + 3 }, (_, index) => pdf(`cv-${index}.pdf`));
    const { items, overflow } = addFiles([], files, counter());
    expect(items).toHaveLength(MAX_CV_BATCH);
    expect(overflow).toBe(3);
  });
});

describe("nextReady", () => {
  const items = [item(1, "ready"), item(2, "saved"), item(3, "ready"), item(4, "failed")];

  it("moves forward, wraps around and never returns the current draft", () => {
    expect(nextReady(items, null)?.id).toBe(1);
    expect(nextReady(items, 1)?.id).toBe(3);
    expect(nextReady(items, 3)?.id).toBe(1);
    expect(nextReady([item(1, "ready")], 1)).toBeNull();
    expect(nextReady([item(1, "saved")], null)).toBeNull();
  });
});

describe("sameEmailFiles", () => {
  it("matches read drafts by email, ignoring case and unread files", () => {
    const items = [
      item(1, "ready", "Aziz@Example.com"),
      item(2, "saved", "aziz@example.com "),
      item(3, "failed", "aziz@example.com"),
      item(4, "ready", "other@example.com"),
    ];
    expect(sameEmailFiles(items, items[0])).toEqual(["cv-2.pdf"]);
    expect(sameEmailFiles(items, items[3])).toEqual([]);
    expect(sameEmailFiles([item(1, "ready"), item(2, "ready")], item(1, "ready"))).toEqual([]);
  });
});

describe("rateLimitWait", () => {
  it("follows the server within sane bounds", () => {
    expect(rateLimitWait(undefined)).toBe(10);
    expect(rateLimitWait(0)).toBe(1);
    expect(rateLimitWait(2.2)).toBe(3);
    expect(rateLimitWait(3600)).toBe(60);
  });
});

describe("parseYears", () => {
  it("accepts empty or 0-60, with a comma or a dot", () => {
    expect(parseYears("")).toBeNull();
    expect(parseYears(" 6,5 ")).toBe(6.5);
    expect(parseYears("60")).toBe(60);
    expect(parseYears("61")).toBeUndefined();
    expect(parseYears("-1")).toBeUndefined();
    expect(parseYears("five")).toBeUndefined();
  });
});
