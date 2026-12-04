# Dependencies

Use this when several routes need the same code run first, and its result.

A [dependency](glossary.md#dependency) is a function whose result a
[handler](glossary.md#handler) receives. Put code shared by routes there: who
is signed in, a database connection, a permission check.

```python
from typing import Annotated, Optional

import msgspec

from korvex import App, Cookie, Depends, HTTPException

app = App()


class User(msgspec.Struct):
    id: int
    name: str


class Users:  # your storage
    async def by_session(self, session): ...


users = Users()


async def current_user(session: Optional[str] = Cookie(None)) -> User:
    user = await users.by_session(session)
    if user is None:
        raise HTTPException(401, "sign in first")  # the request stops here
    return user


@app.get("/me")
def me(user: User = Depends(current_user)) -> User:
    return user


CurrentUser = Annotated[User, Depends(current_user)]  # one name for every use
```

`me` receives the user that `current_user` returns. If nobody is signed in,
`current_user` raises a 401 and `me` never runs.

- A dependency takes parameters like a handler: query, headers, cookies,
  body, path, the request, and other dependencies. It can be sync or
  async.
- `Annotated` names it once for all uses (`CurrentUser` above), then
  `def me(user: CurrentUser)`.

## Guarding routes

To check without using the result, list it in `dependencies=`, on a
route, a group or a WebSocket:

```python
from korvex import App, Depends


async def current_user(): ...  # as above


app = App()
api = app.group("/api", dependencies=[Depends(current_user)])  # every route of /api
```

## Setup and teardown

A dependency that `yield`s is torn down after the handler:

```python
from typing import Annotated

import msgspec

from korvex import App, Depends

app = App()


class Task(msgspec.Struct):
    id: int


class User(msgspec.Struct):
    id: int


class Pool:  # your connection pool
    async def acquire(self): ...

    async def release(self, connection): ...


pool = Pool()


async def current_user() -> User: ...  # as above


CurrentUser = Annotated[User, Depends(current_user)]  # as above


async def database():
    connection = await pool.acquire()
    try:
        yield connection  # the handler runs here
    finally:
        await pool.release(connection)


@app.get("/tasks")
async def tasks(user: CurrentUser, db=Depends(database)) -> list[Task]:
    return await db.tasks_of(user.id)
```

The `finally` block runs after the handler, even if the handler fails.

## In tests

```python
from korvex import App

app = App()


def current_user(): ...  # as above


class User:  # as above
    def __init__(self, id, name): ...


app.dependency_overrides[current_user] = lambda: User(id=1, name="test")
```

replaces a dependency everywhere. See [Testing](testing.md).

## In depth

- **Once per request.** A dependency runs once per request, however many
  parameters ask for it. `Depends(func, cache=False)` runs it each time.
- **Order.** A group's dependencies run before its routes' own.
- **Teardown.** For a streamed response, the teardown waits until the stream
  is sent. An error from the handler is raised at the `yield`, so `except`
  and `finally` work there. The error still gets its usual response.
- **Errors.** Validation errors from dependencies and from the handler come
  together in one 422. A dependency can also `raise Abort(response)` to send
  that exact response: a redirect to the sign-in page, say. See
  [Errors and hooks](errors-and-hooks.md).

Next: [Errors and hooks](errors-and-hooks.md).
