# FortIRL blaster, version 0.5

A rifle-shaped shell for the phone, 620 mm long, in twelve printed parts: a
full stock, a receiver with the grip, trigger and magazine, a handguard, and
a round barrel shroud with an orange muzzle. The phone sits across the top in
a two-jaw clamp that adjusts to its width. The trigger and the magazine each
carry a small magnet; two sensors and one small board inside tell the app
when you fire and reload. A thirteenth part, a stand, slides onto a rail
under the front of the barrel so the gun can be stood on a table.

**This is an early version. It has not been printed.** The files are valid
solids and the parts do not collide in the model, but fits, spring feel, the
grip in a real hand and the phone clamp can only be proven by printing it.
Expect to change a few numbers after the first print.

## What changed from version 0.4: a stand

- **A stand that slides on and off** (`stand.stl`). Seen from the front it
  is an A, 110 mm tall, with two feet 88 mm apart. Its feet are on the same
  plane as the foot of the grip, so the gun sits level on a table on those
  two things, barrel parallel to the table, stock and magazine clear of it.
  About a third of the gun's weight (with a phone on it) rests on the stand.
  With the phone up top the weight sits 137 mm above the table, and the
  model says the gun can lean about 10 degrees to either side before it
  falls over: fine on a table, not proof against a knock. The narrow foot
  of the grip is what limits it. Wider feet help a little (`FOOT_SPREAD`).
- **How it goes on.** Under the front of the barrel shroud there is now a
  short dovetail rail (24 mm long, 14 mm wide at the bottom), printed as
  part of the shroud. The stand's slot is the rail's own shape. Slide it on
  from the muzzle end: it passes under the muzzle cap, stops against the
  rail's sloped front end, and a spring leaf in the floor of its slot
  clicks into a groove under the rail. A firm pull forwards brings it off.
  There are no screws and no loose pieces.
- **The barrel shroud can no longer turn.** It used to be free to rotate in
  its socket, which did not matter when nothing hung from it. Now a bar
  across the back of the socket sits in a slot across the shroud's root.
  The bar is off-centre, so the shroud only goes in with the rail
  underneath. **This changes the shroud and both handguard pieces**: a
  version 0.4 shroud or handguard will not fit a version 0.5 one.
- The shroud has no vent slot straight underneath any more: the rail is
  there.
- The spring leaf bends within the layers of the print, not across them
  (the stand prints on its back, and the leaf runs across the slot), so it
  should not split along layer lines. It moves 0.65 mm.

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
print/*.stl        thirteen parts, already turned the way they should sit on the printer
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
| barrel_shroud | 36 x 46 x 167 | stands on its front end; needs 170 mm of height. The rail is on its side as it prints; its sloped end is what lets it print without supports |
| muzzle | 42 x 42 x 34 | stands on its front face; print in orange |
| magazine | 52 x 27 x 108 | stands on its base plate |
| clamp_base | 43 x 90 x 52 | the bottom jaw |
| clamp_jaw | 81 x 122 x 29 | the top jaw, on its back |
| trigger | 28 x 51 x 8 | |
| stand | 88 x 111 x 30 | on its back; 65 cm3, about 36 g at 15% infill. Use 4 walls: the legs carry the gun |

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
  it will not slide. Print the stand first, with a short test piece of the
  rail if you can, before committing to the 167 mm shroud.
- **The stand's click.** The ridge on the spring leaf reaches 0.65 mm into
  the groove (`CATCH_BITE`) and the leaf is 1.1 mm thick (`LEAF_T`). If it
  falls off when the gun is carried, raise the bite to 0.8; if it is hard to
  pull off, thin the leaf to 0.9. PETG is kinder to the leaf than PLA.
- Whether the gun stands steady. The feet are hard plastic: stick-on felt or
  rubber dots stop it sliding on a smooth table.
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
