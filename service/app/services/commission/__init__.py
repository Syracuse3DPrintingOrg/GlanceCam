"""Take a camera from its factory state to one that can be left on a wall.

``factory`` knows how each maker's cameras come out of the box and which logins
they were given. ``drivers`` speak to one camera with an administrator login,
over ONVIF or the maker's own interface. ``profiles`` hold what every camera on
a job gets, and ``run`` applies one to a camera, a step at a time.
"""
