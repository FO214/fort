"""FortIRL mapping pipeline.

A player walks through a building filming with a phone. This package turns
that scan into two things:

* `map.json`: a floor plan the game server can load (walls, doors, a route
  graph for zombies, spawn points, a start and an extraction point).
* `loc.npz`: a positioning database, so that later a single camera frame is
  enough for a phone to find where it is on that map, with no GPS.

The stages, in the order `fortmap.run` calls them:

    scan      read the upload (video clips or loose frames) and pick frames
    features  find SIFT keypoints in every frame
    pairs     decide which frames to compare, and match them
    sfm       recover the camera path and a cloud of 3D points (COLMAP)
    level     find the floor, which way is up, and the real-world scale
    floorplan trace walkable space, walls and doors by casting rays
    navgraph  lay out the route graph, spawn points and extraction point
    mapfile   assemble map.json
    validate  refuse a map the game server would reject
    locdb     write the positioning database
    preview   draw the floor plan as a picture

`localize` answers "where was this frame taken?" from a finished map, and
`serve` wraps it in the HTTP service the app calls.
"""

__version__ = "0.1.0"
