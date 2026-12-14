# plugin: heartbeat_probe
# layer: heart
# name: 心跳探针
# dims: beat
"""演示用的原生插件：没有任何 # plugin / # layer 注释。

用来验证推断兜底：名字里有 heartbeat，面板会把它归到 heart 层，
状态是「待确认」（黄灯），点确认后才写进 loop/plugins.json。
删掉这个文件，黄灯条目会跟着消失。
"""


def beat():
    return 'tick'
