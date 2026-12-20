# Self-hosted frontend dependencies

CampusDorm serves the pinned upstream files below through Django static files. The Bootstrap bundle includes Popper 2.11.8. The CSS retains upstream relative font URLs.

| File under `static/vendor` | SHA-384 (Base64) |
| --- | --- |
| `bootstrap-5.3.3/LICENSE` | `Od3qiqwbKwD6NhqWJwcwToq0ndDcfh/DtkFeUTQRim6Is0vZwJjyyEJGCvzR8nYQ` |
| `bootstrap-5.3.3/dist/css/bootstrap.min.css` | `QWTKZyjpPEjISv5WaRU9OFeRpok6YctnYmDr5pNlyT2bRjXh0JMhjY6hW+ALEwIH` |
| `bootstrap-5.3.3/dist/css/bootstrap.min.css.map` | `LwyFPAYeWO3SJbG/pZ2F2/f6nZxkMKWlkH/ElWNjvUD3ILLrbzetzX8ShggJy4Of` |
| `bootstrap-5.3.3/dist/js/bootstrap.bundle.min.js` | `YvpcrYf0tY3lHB60NNkmXc5s9fDVZLESaAA55NDzOxhy9GkcIdslK1eN7N6jIeHz` |
| `bootstrap-5.3.3/dist/js/bootstrap.bundle.min.js.map` | `Vgvn9G4A9CfS51jXa46jlIkMKKuYr7Yx/s0g5vKRDoo0LbYA2yj5uVeF42qc0AJf` |
| `bootstrap-icons-1.11.3/LICENSE` | `LfT9QJSWg5rdFgGpoZQZYmAgmK8qoIufiu7WaZdEtHliNaP0yBEkDhBsr0PFCk4S` |
| `bootstrap-icons-1.11.3/font/bootstrap-icons.min.css` | `XGjxtQfXaH2tnPFa9x+ruJTuLE3Aa6LhHSWRr1XeTyhezb4abCG4ccI5AkVDxqC+` |
| `bootstrap-icons-1.11.3/font/fonts/bootstrap-icons.woff` | `jiOBsoZ7OEMAq7BXRR05+D5H/5Lna7TAlXVGHhkfH68p5P1eKJTeI4KCIOfBzG/O` |
| `bootstrap-icons-1.11.3/font/fonts/bootstrap-icons.woff2` | `QV+/zNG6sFIQ/qAWRxaR4sjpF37wr046d3pTS5QlogmJfbmyeiWip4YIIGmdK4pa` |
| `popper-core-2.11.8/LICENSE.md` | `RRbMTt7ysPZNz3DqLd2FeQKDYlDRic+XMyjnqyEHZ3Hx45ZNiCWPTNPlsbBD0z8Z` |

Sources and licenses

- [Bootstrap 5.3.3 npm package](https://registry.npmjs.org/bootstrap/-/bootstrap-5.3.3.tgz)
- [Bootstrap Icons 1.11.3 npm package](https://registry.npmjs.org/bootstrap-icons/-/bootstrap-icons-1.11.3.tgz)
- [Popper 2.11.8 npm package](https://registry.npmjs.org/@popperjs/core/-/core-2.11.8.tgz)

The provisioning receipt now restricts CSS and fonts to the application origin. A sitewide policy still needs report-only verification. Bootstrap CSS uses data-URI images, and interactive components must be exercised under the proposed policy.

Django `collectstatic` copied the pinned CSS, JavaScript, fonts and source maps to a disposable static root. The Bootstrap bundle passed Node syntax checking. Chrome loaded Bootstrap 5.3.3 and the local WOFF2 font, completed sign-in and opened and dismissed authenticated mobile navigation, with every nonlocal page request blocked. The smoke covered the landing page, login and dashboard. Campus ingress, screen-reader and saved-password autofill checks remain release work.
