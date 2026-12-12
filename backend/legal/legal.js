const contents = document.querySelector(".contents details");
const phone = matchMedia("(max-width: 720px)");
function setLayout() {
  contents.open = !phone.matches;
}
setLayout();
phone.addEventListener("change", setLayout);

const sections = [...document.querySelectorAll("h2")];
const links = sections.map(section => {
  const link = document.createElement("a");
  link.href = "#" + section.querySelector("a").name;
  link.textContent = section.textContent;
  contents.append(link);
  return link;
});

function highlight() {
  const atEnd = scrollY + innerHeight >= document.documentElement.scrollHeight - 1;
  const index = atEnd ? sections.length - 1 :
    Math.max(0, sections.findLastIndex(section => section.getBoundingClientRect().top <= 80));
  links.forEach((link, i) => {
    if (i === index) link.setAttribute("aria-current", "location");
    else link.removeAttribute("aria-current");
  });
}
addEventListener("scroll", highlight, { passive: true });
addEventListener("resize", highlight);
highlight();
