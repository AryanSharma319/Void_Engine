# Void Engine — Blue theme update

## Changes
- Shifted the existing violet/purple accent palette toward a cool blue palette while retaining the dark, layered interface and existing cyan/green status colors.
- Updated purple-toned gradients, borders, icon accents, code styling, chat welcome treatment, composer focus states, and active navigation styling.
- Added restrained route-entry and card-entry animations, subtle brand-mark glow, and hover lift transitions for interactive cards and controls.
- Preserved the existing React components, API service, routes, chat behavior, and backend contracts. This update is a visual-only CSS change.

## Motion accessibility
The stylesheet respects `prefers-reduced-motion: reduce`, disabling the added animations for users who request reduced motion.

## Build verification
A production build could not be completed from this uploaded archive because its included `node_modules` directory is incomplete (`typescript/bin/tsc` is missing). Install dependencies from the lockfile with `npm ci`, then run `npm run build`.
