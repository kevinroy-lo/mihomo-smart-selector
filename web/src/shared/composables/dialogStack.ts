let openCount = 0

export function lockDialogScroll() {
  openCount += 1
  if (openCount === 1) document.documentElement.classList.add('dialog-open')
}

export function unlockDialogScroll() {
  if (openCount === 0) return
  openCount -= 1
  if (openCount === 0) document.documentElement.classList.remove('dialog-open')
}
