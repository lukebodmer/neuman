"use strict";

// The one way JS draws a glyph. Shapes live in the `<svg class="icon-sprite">`
// block in index.html under semantic `icon-*` ids; callers name the icon, never
// its geometry, so a replacement sprite with the same ids and 24x24 grid swaps
// the whole set (D166). Keeping the shapes in the document lets `currentColor`
// and the `.icon` rule in neuman.css paint them, with no request at runtime.
function icon(name, className) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("class", className ? `icon ${className}` : "icon");
  svg.setAttribute("aria-hidden", "true");
  const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
  use.setAttribute("href", `#icon-${name}`);
  svg.append(use);
  return svg;
}

// Extension fallback marks are part of the same sprite; an extension id maps
// to a symbol name, and an unknown one gets the generic mark.
const EXTENSION_ICONS = {
  security: "shield-check",
  home_lab: "extension-home-lab",
  blender: "extension-blender",
  slicer: "extension-slicer",
  change_review: "extension-change-review",
};

function extensionIconName(id) {
  return EXTENSION_ICONS[id] || "extension-generic";
}
