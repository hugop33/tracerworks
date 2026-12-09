import * as React from 'react'

export const useHorizontalScroll = (ref: React.RefObject<HTMLDivElement | null>) => {
  const [hasHorizontalScroll, setHasHorizontalScroll] = React.useState(false)
  const [canScrollLeft, setCanScrollLeft] = React.useState(false)
  const [canScrollRight, setCanScrollRight] = React.useState(false)

  React.useEffect(() => {
    const element = ref.current
    if (!element) return

    const checkScroll = () => {
      const hasScroll = element.scrollWidth > element.clientWidth
      setHasHorizontalScroll(hasScroll)

      if (hasScroll) {
        const canScrollLeft = element.scrollLeft > 0
        const canScrollRight = element.scrollLeft < element.scrollWidth - element.clientWidth
        setCanScrollLeft(canScrollLeft)
        setCanScrollRight(canScrollRight)
      } else {
        setCanScrollLeft(false)
        setCanScrollRight(false)
      }
    }

    // Local patch (ui-horizontal-scroll-content.patch): the table's rows
    // arrive after the mount (a screen reads, then fills): watch the content's
    // size too, not only the window's, and read the scroll afresh each time.
    const observer = new ResizeObserver(checkScroll)
    observer.observe(element)
    if (element.firstElementChild) observer.observe(element.firstElementChild)

    checkScroll()
    element.addEventListener('scroll', checkScroll)
    window.addEventListener('resize', checkScroll)

    return () => {
      observer.disconnect()
      element.removeEventListener('scroll', checkScroll)
      window.removeEventListener('resize', checkScroll)
    }
  }, [ref])

  return { hasHorizontalScroll, canScrollLeft, canScrollRight }
}
