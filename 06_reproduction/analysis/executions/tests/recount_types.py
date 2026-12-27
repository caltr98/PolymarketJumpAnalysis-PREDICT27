"""One trade, as stored by records.h."""
import numpy as np
FILL = np.dtype([("market", "i4"), ("bl", "u4"), ("li", "u4"), ("ts", "i4"), ("end", "i4"), ("finish", "i8"), ("cat", "u1"), ("kind", "u1"), ("up", "u1"), ("m", "u8"), ("t", "u8"), ("tx", "u8"),
                 ("sl", "i8"), ("oh", "u8"), ("th", "u8"), ("q", "i8"), ("rounded", "i8"), ("price", "f8"), ("jump", "u1"), ("circ", "u1"), ("exact", "u1"), ("ok", "u1"), ("missing", "u1")])
