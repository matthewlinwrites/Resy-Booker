import { useState } from 'react'

export interface Reviewer {
  name: string
  key: string
}

const STORAGE = 'resy-booker.reviewer'

/** Reviewer name + key kept in localStorage (dev convenience; the key is a shared dev secret). */
export function useReviewer(): [Reviewer, (r: Reviewer) => void] {
  const [reviewer, setReviewer] = useState<Reviewer>(() => {
    try {
      return { name: '', key: 'dev-reviewer-key', ...JSON.parse(localStorage.getItem(STORAGE) ?? '{}') }
    } catch {
      return { name: '', key: 'dev-reviewer-key' }
    }
  })
  const save = (r: Reviewer) => {
    localStorage.setItem(STORAGE, JSON.stringify(r))
    setReviewer(r)
  }
  return [reviewer, save]
}
