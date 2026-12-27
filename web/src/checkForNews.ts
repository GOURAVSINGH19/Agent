/** How many checks in a row may find nothing before we stop asking. */
const MAX_CHECKS = 1
const LONGEST_WAIT = 60_000
/** Once stopped, checking starts again when the person has paused for this long. */
const PAUSE = 1000
/** Using the page never causes a check sooner than this after the last one. */
const MIN_GAP = 30_000

/**
 * Runs `check` after `firstWait`, and again for as long as it finds something new.
 *
 * `check` says if there was news, or null if it did not look. After it stops, it starts again
 * when the person uses the page or comes back to it. Gives a function that ends it for good.
 */
export function checkForNews(
  check: () => Promise<boolean | null>,
  firstWait: number,
): () => void {
  let timer: ReturnType<typeof setTimeout> | undefined
  let round = 0 // a check still running from an earlier round must not start another timer
  let left = MAX_CHECKS
  let due = 0 // when the next check runs
  let lastCheck = -Infinity
  let resuming = false // waiting for the person to pause

  function start(delay: number) {
    clearTimeout(timer)
    const mine = ++round
    let wait = firstWait
    left = MAX_CHECKS
    const next = (ms: number) => {
      due = Date.now() + ms
      timer = setTimeout(async () => {
        resuming = false
        const news = await check().catch(() => false)
        if (mine !== round) return
        if (news !== null) lastCheck = Date.now()
        if (news) {
          left = MAX_CHECKS
          wait = firstWait
        } else if (news === false) {
          left -= 1
          wait = Math.min(wait * 2, LONGEST_WAIT)
        }
        if (left > 0) next(wait)
      }, ms)
    }
    next(delay)
  }

  // Each key or click moves the check back, so typing causes one check and not one per key.
  const resume = () => {
    if (document.visibilityState !== 'visible') return
    const now = Date.now()
    const at = Math.max(now + PAUSE, lastCheck + MIN_GAP)
    if (left > 0 && !resuming && due <= at) return // one is already coming, or running
    resuming = true
    start(at - now)
  }

  start(firstWait)
  window.addEventListener('focus', resume)
  document.addEventListener('visibilitychange', resume)
  document.addEventListener('pointerdown', resume)
  document.addEventListener('keydown', resume)
  return () => {
    clearTimeout(timer)
    round += 1
    window.removeEventListener('focus', resume)
    document.removeEventListener('visibilitychange', resume)
    document.removeEventListener('pointerdown', resume)
    document.removeEventListener('keydown', resume)
  }
}
