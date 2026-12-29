DEFAULTS = {"abr": [80,140,144,175,220,250], "vbr": [2,3,4,5,6,8], "cbr": [80,128,145,160,192,256], "opus": [20], "m4a": [144]}
DEFAULT_LEVEL = {"abr": 144, "vbr": 3, "cbr": 128}
def validate(mode, value):
    n = int(value)
    if mode == "vbr" and 0 <= n <= 9: return n
    if mode in ("abr","cbr","opus","m4a") and 8 <= n <= 320: return n
    raise ValueError("Invalid level")
def lame_args(mode, level):
    n = validate(mode, level)
    if mode == "vbr": return ["-q", "0", "-V", str(n)]
    if mode == "abr": return ["-q", "0", "--abr", str(n)]
    return ["-q", "0", "--cbr", "-b", str(n)]
