/** Shown for any URL that does not match a route. */

import { Link } from 'react-router-dom'

export function NotFoundPage() {
  return (
    <div className="page">
      <h1 className="page__title">No such page</h1>
      <p className="page__lede">
        That address does not match any section of the dashboard.{' '}
        <Link to="/">Return to the overview</Link>.
      </p>
    </div>
  )
}
