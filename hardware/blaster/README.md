# FortIRL blaster, version 0.6

A rifle-shaped shell for the phone, 620 mm long, in twelve printed parts: a
full stock, a receiver with the grip, trigger and magazine, a handguard, and
a round barrel shroud with an orange muzzle. The phone sits across the top in
a two-jaw clamp that adjusts to its width. The trigger and the magazine each
carry a small magnet; two sensors and one small board inside tell the app
when you fire and reload. Three more small parts make a folding stand (two
thin legs, like a bipod) that slides onto a rail under the front of the
barrel: legs down, the gun stands on a table; legs up, they lie flat under
the barrel for carrying.

**This is an early version. It has not been printed.** The files are valid
solids and the parts do not collide in the model, but fits, spring feel, the
grip in a real hand and the phone clamp can only be proven by printing it.
Expect to change a few numbers after the first print.

## What changed from version 0.4: a folding stand

Version 0.5 had a one-piece stand shaped like an A. It was bulky and could
not fold. Version 0.6 replaces it with this one.

- **Two thin legs under the front of the barrel.** Three printed parts
  (`stand_head`, `stand_leg_L`, `stand_leg_R`) and four screws, about 19 g
  together. The legs are 8 mm wide and 6 mm thick. Print them in black.
- **Legs down, the gun stands.** The feet are 111 mm apart, on the same
  plane as the foot of the grip, so the gun sits level on a table on those
  two things, barrel parallel to the table, stock and magazine clear of it.
  About a third of the gun's weight (with a phone on it) rests on the
  stand. The model says it can lean about 11 degrees to either side before
  it falls over: fine on a table, not proof against a knock. The legs lean
  8 degrees forward, so the weight of the gun pushes each one against its
  stop instead of folding it.
- **Legs up, it carries.** Each leg swings 98 degrees back, towards the
  magazine, and lies along the underside of the barrel, 1.1 mm from it.
  Folded, the stand is 35 mm wide (the barrel is 36) and hangs 16 mm below
  the barrel. The tips of the legs tuck 3 mm under the bevel at the front of
  the handguard.
- **Why it folds narrow.** The sides of the stand's head slope 20 degrees,
  and each leg turns on a screw that is square to its side. Swung down, the
  legs lean outwards; swung back, they lie parallel, one each side of the
  rail. The screw heads are sunk into the legs, so they add no width.
- **It clicks open.** A second screw, 6 mm behind each pivot, rides in a
  curved slot in the leg. The ends of the slot are how far the leg can
  swing. A spring finger along the back edge of the leg carries a tooth: as
  the leg comes down the screw pushes past the tooth (the finger bends
  0.6 mm) and the leg is held open. A firm push folds it again.
- **It clicks shut.** Under the barrel, just ahead of the handguard, are two
  small fins, printed as part of the shroud. As a leg folds up, its far end
  springs 0.8 mm sideways over a ridge at the bottom of a fin and then sits
  between that ridge and a shoulder above it. The leg itself is the spring.
- **On and off, as before.** Under the front of the barrel shroud is a short
  dovetail rail (24 mm long, 14 mm wide at the bottom), printed as part of
  the shroud. With the legs down, slide the stand on from the muzzle end:
  it passes under the muzzle cap, stops against the rail's sloped front
  end, and a spring leaf in the floor of its slot clicks into a groove
  under the rail. A firm pull forwards brings it off. **With the legs
  folded it cannot slide off**: the muzzle cap is in the way. That is on
  purpose, so it cannot work loose while you run with it. To take it off,
  put the legs down first.
- **What stays on the gun** when the stand is off: the rail and the two
  fins.
- **The barrel shroud can no longer turn.** It used to be free to rotate in
  its socket, which did not matter when nothing hung from it. Now a bar
  across the back of the socket sits in a slot across the shroud's root.
  The bar is off-centre, so the shroud only goes in with the rail
  underneath. **This changes the shroud and both handguard pieces**: a
  version 0.4 shroud or handguard will not fit a newer one.
- The shroud has no vent slot straight underneath any more: the rail is
  there.
- Every spring in the stand (the leaf in the head, the finger on each leg)
  bends within the layers of the print, not across them, so it should not
  split along layer lines.

## What changed from version 0.3

- **The body has depth.** It was one flat 30 mm slab. Now each part has its
  own width: stock 30 mm, receiver and handguard 36, the block round the
  magazine 41, trigger guard 14. Where two meet there is a bevelled step.
  The receiver and handguard are bevelled 5 mm along the top, the handguard
  along the bottom too, so it reads as an octagon that runs into the round
  shroud.
- **Things stand proud and sit sunk.** A raised plate carries the insignia.
  There are bosses for the trigger pivot, a selector with its lever and a
  magazine release, a charging handle behind the rail, a cheek rest and a
  butt pad that stand out from the stock, an ejection port sunk into one side
  and a bolt catch on the other, long slots sunk 2.5 mm into the handguard,
  and a rail with undercut sides.
- **The grip is shaped for a hand.** It is an oval at every height, 128 mm
  round at the palm, leaning back 15 degrees. The back swells into the palm
  and hooks rearward at the top, over the web of the hand. The front has
  three grooves that wrap round it, 21 mm apart, for the middle, ring and
  little fingers. It stands on a flared foot. It is 64 mm from the web of the
  hand to the trigger.
- **The magazine** is 24 mm thick below the well instead of 16, with louvres
  down both faces.
- **How it prints changed**, to make all of that possible. See below.
- Screws on the thicker parts are M3 x 25 so every head sits just below the
  surface. The phone clamp is wider to match the body. The root of the barrel
  shroud is 22 mm across instead of 24.

## What is in here

```
print/*.stl        fifteen parts, already turned the way they should sit on the printer
renders/*.png      pictures of the assembled gun, both sides, the grip, the inside,
                   where each piece of hardware goes, the stand, and the print layout
blaster.step       the same parts as solids, for opening in real CAD
blaster.py         the source: every dimension is a number in this file (CadQuery)
schematic.png      the wiring
report.json        the checks the build ran: collisions, magnet distances, sizes
```

## Printing

| File | Size on the bed (mm) | Notes |
|---|---|---|
| body_B_receiver | 205 x 163 x 21 | the largest part |
| body_A_receiver | 177 x 163 x 21 | |
| body_A_stock | 145 x 86 x 18 | |
| body_B_stock | 133 x 86 x 18 | |
| body_A_handguard | 148 x 58 x 19 | |
| body_B_handguard | 132 x 54 x 19 | |
| barrel_shroud | 36 x 46 x 167 | stands on its front end; needs 170 mm of height. The rail and the two fins are on its side as it prints; their sloped ends are what let them print without supports |
| muzzle | 42 x 42 x 34 | stands on its front face; print in orange |
| magazine | 52 x 27 x 108 | stands on its base plate |
| clamp_base | 43 x 90 x 52 | the bottom jaw |
| clamp_jaw | 81 x 122 x 29 | the top jaw, on its back |
| trigger | 28 x 51 x 8 | |
| stand_head | 23 x 11 x 38 | stands on its back face. Print it solid (100% infill): it is small and holds four screws |
| stand_leg_R, stand_leg_L | 15 x 123 x 6 each | flat, the face that meets the head on the bed. Print them solid, in black. PETG is best: each has a spring finger |

- Needs a 220 x 220 mm bed or bigger.
- **The six body pieces print with their inside face on the bed and their
  outside facing up.** That is the flat face where the two sides meet. Seen
  from the bed, the outside only ever rises, so it needs no supports whatever
  its shape, and the detail prints on top where a printer is at its best.
- **The cost is inside.** The pockets open onto the bed, so the far wall of
  each one is printed across thin air, as a bridge. The longest bridges are:
  40 mm across the magazine well (both receiver pieces), 22 mm across the
  board's bay (both handguard pieces), and up to 23 mm over the trigger's
  slot. Most printers bridge these with a little sag, and the magazine has
  0.9 mm of room each side to allow for it. If your printer bridges badly,
  switch supports on for the two receiver pieces and pick them out of the
  magazine well afterwards.
- The round hole for the barrel shroud is drawn as a teardrop, so its roof
  prints without sagging.
- Suggested: 0.2 mm layers, 3 walls, 15 to 20 % infill. PETG is tougher; PLA
  is fine for a first try.
- A brim on the barrel shroud and the magazine is worth it: both are tall and
  narrow.
- Curved and sloped surfaces (the grip, the bevels) show layer steps. Use
  0.12 or 0.16 mm layers on the receiver pieces if you want the grip smoother,
  or sand it.
- The solid volume of the set is about 1,140 cm3. At 15 to 20 % infill that
  is roughly 600 to 700 g of filament. That is an estimate from the volume,
  not a sliced figure.

Side A is the side with the screw heads. Side B has no holes on its outside:
every screw stops inside the plastic. The two sides are cut at different
places along the gun (145 and 322 mm from the butt on side A, 133 and 338 mm
on side B), so the six body pieces overlap like bricks and the screws in the
overlaps hold one section to the next.

## What else you need

- 9 x M3 x 20 screws (stock and grip)
- 18 x M3 x 25 screws (receiver and handguard, the trigger pivot, the magazine stop)
- 4 x M3 x 12 screws (bottom jaw of the phone clamp, two from each side)
- 4 x M3 x 10 button-head screws (the stand's legs). Button heads are low and wide: 1.65 mm tall, 5.7 mm across
- 2 x disc magnets, 3 mm across and 2 mm thick
- 1 x spring from a ballpoint pen, cut to about 20 mm
- 2 x small rubber bands (they pull the top jaw down onto the phone)
- The electronics in `schematic.png`: the board, two Hall switches in the
  three-legged TO-92 package that run on 3.3 V, two 10 kΩ resistors, two
  100 nF capacitors, thin wire, and a short USB-C cable
- Optional: thin foam tape inside both jaws

Black socket-head screws look best: each head sits 0.5 mm below the surface.
The screws cut their own thread in the plastic: the holes in side B are
2.8 mm, the holes in side A are 3.4 mm with a recess for the head.

## Putting it together

1. Press a magnet into the front of the trigger's arm and one into the top of the magazine. A drop of glue if they are loose.
2. Lay the three side B pieces down in a row, hollows up. Their outsides are no longer flat, so rest them on a folded towel.
3. Sensor 1 goes in the small pocket just in front of the trigger's slot, legs up. Sensor 2 lies flat in the pocket above the front of the magazine well, legs forward. Run their wires along the channel to the bay in the handguard.
4. Put the board at the back of the bay, where the wires arrive, with its USB-C socket facing forward. Solder the four wires to it. Plug the cable in, lead it over the screw post and out through the slot in the top.
5. Drop in the trigger (arm up, tail to the rear) and stand the pen spring in the round hole above the tail.
6. Drop in the magazine.
7. Lay the barrel shroud in its socket at the front, with the groove near its root on the rib.
8. Lay the three side A pieces on top. Put in the trigger pivot and magazine stop screws first, then the rest: M3 x 20 in the stock and the grip, M3 x 25 everywhere else.
9. Push the orange muzzle onto the front of the shroud. A drop of glue if it is loose.
10. Sit the bottom jaw over the top rail like a saddle, behind the cable slot, so its holes line up with the two small holes on each side of the body, and screw it in from both sides.
11. Slide the top jaw's two legs down into the square guides on the bottom jaw. Loop a rubber band on each side, from the peg on the top jaw to the peg on the bottom jaw.
12. The stand. Hold a leg against a sloping side of the head with its sunk channel facing out and its spring finger (the thin strip with a gap beside it) to the rear. Put one screw through the round hole into the front hole in the head, and one through the curved slot into the hole behind it. Tighten each until the head touches, then back it off a quarter turn so the leg swings freely. Do the same on the other side with the other leg. The screws cut their own thread in the head.
13. Swing both legs down until they click. Slide the stand onto the rail under the barrel from the muzzle end until it stops and clicks. To fold, push each leg back and up until its tip clicks into the fin under the barrel.

## Where the hardware goes

See `renders/8-hardware-spots.png`. Every pocket is cut half into each side,
so the parts drop into side B and side A closes over them.

| Part | Its place | Size of the place |
|---|---|---|
| Magnet 1 | a round pocket in the front of the trigger's arm | 3.2 mm across, 2.2 mm deep |
| Magnet 2 | a round pocket in the top of the magazine | 3.2 mm across, 2.2 mm deep |
| Sensor 1 | upright, in front of the trigger's slot, behind a 1 mm wall | 1.9 x 4.6 x 4.6 mm, with a slot above for its legs |
| Sensor 2 | lying flat above the front of the magazine well | 3.6 x 1.9 x 4.6 mm, with a slot ahead for its legs |
| Wires | a channel along the top of the receiver, from sensor 1 to the bay | 5 x 4 mm, 86 mm long |
| Board | the bay in the handguard | 86 x 22 x 14 mm, with a screw post 66 mm from its back |
| Cable | a slot in the top rail, ahead of the phone clamp | 6 x 7 mm |
| Spring | a round hole above the trigger's tail | 6.2 mm across, 13 mm deep |

Each sensor's flat, printed face points at its magnet: sensor 1 faces back
towards the trigger, sensor 2 faces down towards the magazine. Four wires run
in the channel: 3.3 V, ground, and one signal from each sensor.

## How the mechanism is meant to work

- **Trigger.** It turns on one screw. Pulling it swings the magnet in its arm
  from 11.4 mm to 4.6 mm from sensor 1, which sits behind a 1 mm wall. The pen
  spring pushes down on the trigger's tail to return it.
- **Reload.** The magazine hangs 12 mm low. Slap it up and the magnet in its
  top goes from 14.9 mm to 2.9 mm from sensor 2. It drops back when you let go.
  A screw through a slot stops it falling out. The thick part of the magazine
  stops 2 mm short of the well's mouth, so it never takes the blow.
- **Phone.** It lies on its side across the gun, screen towards you. Its lower
  long edge sits in the channel of the bottom jaw. Lift the top jaw, put the
  phone in, let the jaw down onto the upper edge; the rubber bands hold it
  there. It takes phones from about 58 to 95 mm wide and up to about 14 mm
  thick, case included. The legs stay 39 mm or more deep in their guides
  across that whole range. The jaws hold the middle of the phone and leave
  both ends clear, so the cable reaches the port and the camera is not covered.
- **Barrel shroud.** A rib in its socket sits in a groove near the shroud's
  root, so it cannot pull out once the two sides are screwed together. It is
  hollow and for looks only.

## Things to check on the first print

- **The grip in your hand.** It is sized for an average adult hand. The
  numbers that matter are in `blaster.py`: `GRIP` (its shape at each height),
  `FINGER_PITCH` (21 mm between grooves) and `FINGER_DEEP` (3.5 mm). For
  smaller hands try a pitch of 19.
- Whether the magazine slides freely in a well whose side walls were printed
  as bridges, and falls back on its own. It has 0.3 mm of room front and back
  and 0.9 mm each side.
- How the trigger feels. The spring, the 4 degrees of rest and the 19 degrees of pull are guesses. Its slot's walls are bridges too, with 0.5 mm of room each side.
- Whether the sensor fires at a good point in the pull. Use a Hall switch
  that works with either pole of the magnet and has an operate point of
  roughly 5 to 10 mT. A more sensitive one fires earlier in the pull.
- Whether the shroud is a snug fit in its socket and the muzzle on the shroud (0.25 mm clearance a side).
- **The stand's fit on its rail.** There is 0.3 mm of room each side and
  underneath (`STAND_FIT`). Too loose and the gun rocks on it; too tight and
  it will not slide. Print the stand's head first, with a short test piece
  of the rail if you can, before committing to the 167 mm shroud.
- **The click onto the rail.** The ridge on the spring leaf reaches 0.65 mm
  into the groove (`CATCH_BITE`) and the leaf is 1.1 mm thick (`LEAF_T`). If
  the stand pulls off too easily raise the bite to 0.8; if it is hard to
  pull off, thin the leaf to 0.9.
- **The click as a leg opens.** The tooth reaches 0.8 mm into the screw's
  path (`CLICK`), and the finger that carries it is 1.6 mm thick and 10 mm
  long (`FINGER_T`, `FINGER_LEN`). Too stiff: lengthen the finger to 12 or
  lower the click to 0.6. Too weak (the legs fold when you set the gun
  down): raise the click to 1.0. In PLA the finger may crack in time; PETG
  is the safer choice for the legs.
- **The click as a leg folds.** The ridge on each fin reaches 0.8 mm past
  the leg's face (`KEEP_BITE`), with 0.35 mm of room beside the leg
  (`KEEP_GAP`). If a leg drops when you run, raise the bite to 1.1.
- **The leg screws.** A leg turning on a screw can slowly turn the screw. If
  one works loose, put a drop of thread-locking glue on it. Do not clamp
  the legs tight: they should swing freely and be held only by the clicks.
- **The corner by the muzzle.** As a leg folds, its top back corner passes
  0.8 mm behind the muzzle cap. If it rubs, the cap is sitting too far back
  on the shroud, or lower `FINGER_TOP`.
- Whether the gun stands steady. Each foot is 9 x 7 mm of hard plastic: a
  small stick-on felt or rubber dot stops it sliding on a smooth table and
  makes it less likely to fold if the gun is pushed along.
- Whether the board, its plug and the cable fit the bay. A 23 mm board and a
  plug take about 45 mm of its 86 mm. A short, thin cable or a right-angle plug makes it easier.
- Whether the top jaw slides freely in its guides (0.25 mm clearance a side) without rocking.
- Whether the rubber bands hold a heavy phone steady when you swing the gun. If not, use stronger bands or two a side.
- Whether the magnets upset the phone's compass. They are small on purpose, and the phone sits 60 mm or more above them.
- Whether the fine marks (the name on the cheek rest is 7 mm tall) come out clean. They are on top surfaces now, which helps. Use a 0.4 mm nozzle.

## Changing it

Everything is in `blaster.py`. Near the top, each mass of the body is a shape
drawn from the side (`STOCK`, `RECEIVER`, `HANDGUARD`, ...) and a width
(`T_STOCK`, `T_BODY`, ...). `GRIP` is the grip. `make_body()` adds the raised
and sunk detail, the pockets and the screws. Run it (it needs `cadquery` and
`trimesh`) and it rewrites the STL files, the STEP file, and `report.json`,
which lists whether anything collides, how close each magnet gets to its
sensor, and the size of every part on the bed.
