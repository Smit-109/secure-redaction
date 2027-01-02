const captions = [
  "Look for three private details in this fictional record.",
  "Two suggestions. Can you spot the case ID the detector missed?",
  "A reviewer added the case ID. This illustration only previews the masks."
];
const buttons = document.querySelectorAll(".steps button");
buttons.forEach((button, index) => button.addEventListener("click", () => {
  document.querySelector("#paper").dataset.step = index;
  buttons.forEach(item => item.setAttribute("aria-pressed", String(item === button)));
  document.querySelector("#note").textContent = captions[index];
}));
const copy = document.querySelector("#copy");
copy.addEventListener("click", async () => {
  const source = document.querySelector("#commands");
  try {
    await navigator.clipboard.writeText(source.textContent);
    copy.textContent = "Copied";
  } catch {
    const range = document.createRange();
    range.selectNodeContents(source);
    const selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
    copy.textContent = "Selected";
  }
});
