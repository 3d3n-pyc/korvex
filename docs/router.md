# The standalone router

A router decides which handler answers a request, from its path (`/users/42`)
and its method (`GET`, `POST`...). `korvex.router` is Korvex's Rust router on
its own, to build something of your own on top. It maps a path and a method
to a handler **name** and never calls your code. An app doesn't need it:
`App` uses it inside.

```python
from korvex.router import Router

router = Router()
router.get("/users/{id:int}", "get_user")
router.post("/users", "create_user", middleware=["auth"])

router.match("/users/42")  # ("get_user", {"id": 42}, ())
router.match("/users", "POST")  # ("create_user", {}, ("auth",))
router.match("/nope")  # None
router.match("/users", "DELETE")  # raises MethodNotAllowed, .allowed == ["POST"]
```

You add routes with a path, a method and a name of your choice. `match()`
gives back the name and the values taken from the path, or `None` when
nothing fits.

The path syntax is the App's: see [Routes](routes.md#path-parameters).

| Method | Does |
|---|---|
| `route(path, handler, *, method="GET", middleware=None)` | Registers a route, or replaces it. |
| `get`, `post`, `put`, `patch`, `delete`, `head`, `options` | Shortcuts for `route`. |
| `match(path, method="GET")` | `(handler, params, middleware)`, `None`, or raises `MethodNotAllowed`. |
| `remove(path, method="GET")` | Removes a route; returns whether it was there. |
| `routes()` | Every route, as `(path, method, handler, middleware)`. |
| `group(prefix, *, middleware=None)` | A `RouteGroup`, below. |
| `constraint(name, regex)`, `constraints()` | Your own parameter types: `{post:slug}`. |

```python
api = router.group("/api", middleware=["auth"])
api.get("/users", "list_users")  # GET /api/users, middleware ("auth",)
```

A group has `get()`, `post()`... like the router, `group()` for a nested
one, and `full_path("users")`, which gives `/api/users`.

## In depth

- `middleware` names are given back by `match()`, for your code to run.
- `match()` caches the last 1,024 lookups; adding or removing a route
  clears the cache. Results are read-only, as they're shared.
- An invalid path or method raises `ValueError`.
