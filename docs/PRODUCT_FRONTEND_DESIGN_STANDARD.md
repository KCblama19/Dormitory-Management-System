# Product frontend design standard

A reusable baseline for administrative and operational applications. Adapt the examples to the product's users, information density and component library.

## Hierarchy and foundations

Lead with the task, the record name and its current state. Use typography and spacing to distinguish page title, section headings, form labels and secondary details. Establish a shared type scale and spacing rhythm. A dense desktop workspace can start with 14px body text, 18px section headings and 24–28px page titles, then tune against actual content and zoom. Keep panel padding and gutters consistent.

Build from neutral page and panel surfaces with accessible text and borders. Reserve a brand accent for primary actions, selected navigation and emphasis. Pair semantic status colors with readable labels and keep distinctions consistent across pages. Give each task a clear primary action and keep destructive actions explicit.

## Navigation, records and metrics

- Use task-oriented navigation and breadcrumbs that preserve meaningful parent context. Link to canonical record pages from dashboards, searches and related records.
- Put identity, state and decision-critical facts at the top of a detail page. Show useful child records in the workspace and group configuration and secondary history in disclosures. Use semantic label/value lists for compact metadata.
- Expose only trustworthy dashboard counts. Make actionable counts link to the equivalent, role-scoped filtered directory, and verify the returned population.
- Design tables around comparisons users actually make. Keep real headers, readable record identifiers and explicit keyboard-accessible links. Row activation is an enhancement, and nested links, selections and actions need independent behavior.
- Keep search and filters in GET parameters so Back, refresh and copied URLs work. Use server-side pagination, clear active filters as a group and distinguish an empty result from a service error. Preserve keyboard focus and selected records across pagination when selection is part of a workflow.

## Forms and decisions

- Group fields by decision. Label units and timezone, preserve safe inputs after failure, and put specific errors beside the fields with a summary that helps users reach them. Identifier and password hints should work with legitimate autofill and password managers.
- Support direct date entry for known dates. Add an accessible calendar when browsing dates aids scheduling, with labeled controls, visible bounds and keyboard selection. Show timezone and cutoff semantics where they affect actions.
- Use step progress for genuine stages. Identify the current stage semantically and retain valid work when users move back. Revalidate permissions and reviewed values on submission.
- Use drawers for contextual review, dialogs for short decisions and full pages for complex or directly linked work. Give overlays accessible titles, predictable initial focus and Escape behavior, then return focus to the trigger. Keep native routes usable and preserve queue filters after a decision.
- Use native expandable details for optional history or secondary settings. Make summary labels meaningful while the content is collapsed. Give operation outcomes dismissible feedback and keep consequential errors next to the action.

## Responsive and accessible behavior

Test actual workspace width with navigation, tables and overlays present. Use layouts that wrap naturally and preserve meaningful column or stacked order. Keep contained table scrolling where the relationships require it. Test representative widths from 320 to 1440 CSS pixels, text zoom, long translated labels, keyboard, touch, visible focus, contrast and reduced motion. Check form labels, errors, live announcements, active steps and interactive selections with actual assistive technology. Record browser versions and settings. Distinguish code inspection, automated scans, visual browser checks and spoken screen-reader outcomes.

Use native semantics and progressively enhance them. Read routes, form errors, authorization and mutations work server-side. Maintain CSRF, current-state checks and predictable outcomes through enhancement failures. Maps and grids can offer alternate presentations of the same real state, including a keyboard-operable list or table where appropriate.

## Implementation and review

Use the existing component and token system first. Identify the user role, starting state and expected next action before editing. Follow the feature through its route, policy, selector or service, form and rendered view. Add shared code where it has a demonstrated reuse case. Verify populated, empty, narrow, loading or submission, validation and error states when they exist. Use realistic fictional data, protect private records, and report the exact flows and devices covered.

Avoid visually equal competing actions, giant sparse panels, decorative metrics, false statuses, icon-only controls without names, inaccessible clickable rows, nested scroll traps, tooltips as the sole source of essential information, and layouts held together by shrinking text. Verify responsive and interaction behavior in a browser before calling a workflow complete.
