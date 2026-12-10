ITEMS = ("hair_cover", "gloves", "mask")
STATES = ("present", "absent", "not_assessable", "not_applicable")
VISIBILITIES = ("visible", "partly_visible", "occluded", "too_small")
SPLITS = ("train", "val", "test")
ASSESSABLE_STATES = ("present", "absent")

ANNOTATION_COLUMNS = (
    "clip_id",
    "frame_id",
    "image_path",
    "item",
    "state",
    "visibility",
    "bbox_x1",
    "bbox_y1",
    "bbox_x2",
    "bbox_y2",
)
