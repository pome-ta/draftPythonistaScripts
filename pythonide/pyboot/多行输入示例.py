# -*- coding: utf-8 -*-
"""
多行输入示例：数据之间用换行间隔
在输入框中输入多行（长按选「换行」插入换行），最后一行输入 END 表示结束，按「发送」提交
"""
print("请输入多组数据（每行一个），最后输入 END 表示结束，然后按「发送」：")
lines = []
while True:
    line = input()
    if line.strip().upper() == "END":
        break
    lines.append(line)

if not lines:
    print("未输入任何数据。")
else:
    print(f"\n共收到 {len(lines)} 组数据：")
    for i, item in enumerate(lines, 1):
        print(f"  第 {i} 组: {item}")
