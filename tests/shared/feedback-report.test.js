import assert from "node:assert/strict";
import test from "node:test";
import { parseFeedback, statusColors } from "../../scripts/feedback-report.js";
import { applyReviewDecisions } from "../../scripts/manual-review.js";

test("parses provisional Lab1 credit as a manual-review result", () => {
  const report = parseFeedback(
    "Passed 44/45 Lab 01 checks; 1 check(s) received provisional credit and require manual review. "
    + "ubuntu_username.png: manual review required - exact duplicate of another student's same task (provisional credit);"
    + "lab01_folder_structure.png: missing (0);github_profile.png: passed"
  );

  assert.equal(
    report.summary,
    "Passed 44/45 Lab 01 checks; 1 check(s) received provisional credit and require manual review."
  );
  assert.deepEqual(report.checks, [
    {
      name: "ubuntu_username.png",
      status: "Manual review",
      details: "Exact duplicate of another student's same task."
    },
    {
      name: "lab01_folder_structure.png",
      status: "Missing",
      details: "Required file was not found."
    },
    {
      name: "github_profile.png",
      status: "Passed",
      details: "Required evidence detected."
    }
  ]);
});

test("uses a visible warning color for manual review", () => {
  assert.deepEqual(statusColors("Manual review"), {
    text: "#7d4e00",
    background: "#fff8c5"
  });
});

test("finalized rejection reasons reach only the corresponding student's feedback", () => {
  const student = (id) => ({ enrollment_id: id, github_username: id, status: "graded", obtained: 2, total: 3, feedback: "Passed 2/3 checks. first.png: passed; second.png: passed; third.png: missing (0)" });
  const item = (id, file, note, decision = "invalid") => ({ id: `${id}-${file}`, enrollment_id: id, expected_filename: file, automatic_points: 1, max_points: 1, decision, reviewer_note: note });
  const firstNote = "The build is odd; use an even build number.\nShow the console output.";
  const secondNote = "Evidence belongs to a different task: check the filename.";
  const [first, second] = applyReviewDecisions([student("first"), student("second")], [
    item("first", "FIRST.PNG.png", firstNote), item("first", "second.png", "Private acceptance note", "valid"),
    item("second", "first.png", secondNote), item("second", "second.png", "")
  ]);
  const a = parseFeedback(first.feedback, first.manual_review_changes);
  const b = parseFeedback(second.feedback, second.manual_review_changes);
  assert.equal(a.checks.length, 3);
  assert.deepEqual(a.checks[0], { name: "first.png", status: "Failed", details: `Evidence rejected during manual review. Reviewer note: ${firstNote}` });
  assert.equal(a.checks[1].status, "Passed");
  assert.doesNotMatch(JSON.stringify(a), /Private acceptance note|different task/);
  assert.equal(b.checks[0].details, `Evidence rejected during manual review. Reviewer note: ${secondNote}`);
  assert.equal(b.checks[1].details, "Failed after manual review.");
  assert.doesNotMatch(JSON.stringify(b), /build is odd/);
});

test("a rejected criterion with a note is included even if its filename is absent from the automatic feedback", () => {
  const report = parseFeedback("Passed 1/1 checks. report.pdf: passed", [{ expected_filename: "extra.png", decision: "invalid", reviewer_note: "Wrong task." }]);
  assert.deepEqual(report.checks.at(-1), { name: "extra.png", status: "Failed", details: "Evidence rejected during manual review. Reviewer note: Wrong task." });
});
