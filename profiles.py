DEFAULTS = {"abr": [80,140,144,155,185,220,250], "vbr": [1,3,5,7], "cbr": [80,128,145,160,192,256], "opus": [192], "m4a": [192]}
DEFAULT_LEVEL = {"abr": 144, "vbr": 3, "cbr": 128}
def validate(mode, value):
    n = int(value)
    if mode == "vbr" and 0 <= n <= 9: return n
    if mode in ("abr","cbr","opus","m4a") and 8 <= n <= 320: return n
    raise ValueError("Invalid level")
def lame_args(mode, level):
    n = validate(mode, level)
    if mode == "vbr": return ["-V", str(n)]
    if mode == "abr": return ["--abr", str(n)]
    return ["--cbr", "-b", str(n)]
