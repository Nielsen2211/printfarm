// Spoolmill label: a flat plate with one to three lines of raised or cut-in text.
// Used for name plates, shelf labels, Gridfinity bin labels and spool labels.
// Part of Spoolmill (https://github.com/Nielsen2211/printfarm), AGPL-3.0-only.
// Spoolmill sets the variables below with -D and works out text sizes and places itself (app/generators/labels.py),
// because OpenSCAD can't measure text before 2025.

// Text lines (empty lines are left out)
line1 = "Spoolmill";
line2 = "";
line3 = "";
// Text size per line (OpenSCAD's size) and the height of each line's baseline from the middle, in mm
size1 = 8;
size2 = 5;
size3 = 5;
y1 = -4;
y2 = 0;
y3 = 0;
// Plate size in mm
width = 80;
height = 25;
thickness = 1.6;
// Corner radius in mm
corner = 2;
// "raised" text stands on the plate, "cut" is cut into it
style = "raised";
// How far the text stands up or is cut in (mm)
text_depth = 0.6;
// Raised rim along the edge, its width in mm (0 = none)
rim = 0;
// Holes: "none", "screws" (one each side), "hang" (one at the top), "magnet" (a pocket in the back)
holes = "none";
hole_d = 3.4;
magnet_d = 6.2;
magnet_h = 2.2;
// Text alignment: "center" or "left"
align = "center";
// Room kept free for the holes at each side and at the top, worked out by Spoolmill
side_room = 0;
top_room = 0;
font = "Liberation Sans:style=Bold";
// Which part to make: "all", or for two colours "base" (plate) and "text" (letters and raised edge)
part = "all";

$fn = 48;
eps = 0.01;

all = [[line1, size1, y1], [line2, size2, y2], [line3, size3, y3]];
lines = [for (l = all) if (l[0] != "") l];
n = len(lines);
free_w = width - 2 * side_room;

module plate2d() {
    r = min(corner, width / 2 - eps, height / 2 - eps);
    if (r > 0) offset(r) offset(-r) square([width, height], center = true);
    else square([width, height], center = true);
}

module text2d() {
    x0 = align == "left" ? -free_w / 2 : 0;
    for (l = lines)
        translate([x0, l[2]])
            text(l[0], size = l[1], font = font, halign = align == "left" ? "left" : "center", valign = "baseline");
}

module holes2d() {
    if (holes == "screws")
        for (s = [-1, 1]) translate([s * (width / 2 - side_room / 2), 0]) circle(d = hole_d);
    if (holes == "hang")
        translate([0, height / 2 - top_room / 2 - 0.5]) circle(d = hole_d);
}

module plate() {
    difference() {
        linear_extrude(thickness) difference() { plate2d(); holes2d(); }
        if (style == "cut" && n > 0)
            translate([0, 0, thickness - text_depth]) linear_extrude(text_depth + eps) text2d();
        if (holes == "magnet")
            translate([0, 0, -eps]) cylinder(d = magnet_d, h = min(magnet_h, thickness - 0.6) + eps);
    }
}

// the letters (raised on top, or filling the cut so the top is flat) and the raised edge
module letters() {
    if (n > 0) {
        if (style == "raised")
            translate([0, 0, thickness]) linear_extrude(text_depth) text2d();
        else
            translate([0, 0, thickness - text_depth]) linear_extrude(text_depth) text2d();
    }
    if (rim > 0)
        translate([0, 0, thickness]) linear_extrude(text_depth)
            difference() { plate2d(); offset(delta = -rim) plate2d(); }
}

module label() {
    if (part == "base") plate();
    else if (part == "text") letters();
    else {
        plate();
        if (style == "raised" || rim > 0) translate([0, 0, -eps]) letters_raised_only();
    }
}

module letters_raised_only() {
    if (style == "raised" && n > 0)
        translate([0, 0, thickness]) linear_extrude(text_depth + eps) text2d();
    if (rim > 0)
        translate([0, 0, thickness]) linear_extrude(text_depth + eps)
            difference() { plate2d(); offset(delta = -rim) plate2d(); }
}

label();
