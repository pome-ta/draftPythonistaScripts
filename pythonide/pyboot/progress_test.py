from rich.progress import Progress
import time

with Progress() as progress:
    task = progress.add_task("[cyan]Processing...", total=100)
    
    while not progress.finished:
        progress.update(task, advance=1)
        time.sleep(0.02)

print("Done!")
