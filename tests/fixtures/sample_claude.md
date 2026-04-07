# Project Guidelines

## Overview

This document provides comprehensive guidelines for working with our project. It is important to note that these guidelines should be followed at all times to ensure consistency and quality across the codebase. Please note that all team members are expected to read and understand these guidelines before contributing.

---

## Code Style and Formatting

### General Principles

Please note that all code should follow our established patterns. In order to maintain consistency across the codebase, developers should adhere to the following rules at all times:

- **ALWAYS** use TypeScript for all new files
- **NEVER** use `any` type — use `unknown` and narrow with type guards
- You should be using ESLint and Prettier for all formatting
- It is recommended that you run linting before committing any changes
- **MUST** use strict mode in all TypeScript configurations
- **DO NOT** disable ESLint rules with inline comments without team approval

### Naming Conventions

For the purpose of maintaining readability across the codebase, please follow these naming conventions:

| Type | Convention | Example |
|------|-----------|---------|
| Variables | camelCase | `userName`, `isActive` |
| Constants | UPPER_SNAKE | `MAX_RETRIES`, `API_URL` |
| Types/Interfaces | PascalCase | `UserProfile`, `ApiResponse` |
| Files | kebab-case | `user-profile.ts`, `api-client.ts` |
| Test Files | kebab-case.test | `user-profile.test.ts` |
| CSS Classes | BEM | `block__element--modifier` |

---

### Examples of Good Code Style

Here's an example of how to properly write a service class:

```typescript
// Good example of a service
export class UserService {
  constructor(private readonly db: Database) {}

  async getUser(id: string): Promise<User | null> {
    const result = await this.db.query(
      'SELECT * FROM users WHERE id = $1',
      [id]
    );
    return result.rows[0] ?? null;
  }
}
```

Here's another example showing proper error handling patterns:

```typescript
// Another good example - error handling
try {
  const user = await userService.getUser(userId);
  if (!user) {
    throw new NotFoundError(`User ${userId} not found`);
  }
  return user;
} catch (error) {
  if (error instanceof NotFoundError) {
    return res.status(404).json({ error: error.message });
  }
  logger.error('Unexpected error', { error, userId });
  return res.status(500).json({ error: 'Internal server error' });
}
```

Here's yet another example showing how to write a utility function:

```typescript
// Good utility function example
export function formatCurrency(cents: number, currency = 'USD'): string {
  return new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency,
  }).format(cents / 100);
}
```

---

## Architecture

### Project Structure

At the present time, our project follows a modular architecture. The structure is as follows:

```
src/
├── modules/
│   ├── auth/
│   │   ├── auth.controller.ts
│   │   ├── auth.service.ts
│   │   ├── auth.types.ts
│   │   └── auth.test.ts
│   ├── users/
│   │   ├── users.controller.ts
│   │   ├── users.service.ts
│   │   └── users.test.ts
│   └── billing/
│       ├── billing.controller.ts
│       ├── billing.service.ts
│       └── billing.test.ts
├── shared/
│   ├── database/
│   ├── middleware/
│   └── utils/
├── config/
└── main.ts
```

***

### Database

#### Important Rules

- **MUST** use parameterized queries for all database operations — SQL injection is a critical security risk
- **NEVER** store passwords in plain text — use bcrypt with a minimum of 12 rounds
- **ALWAYS** include `created_at` and `updated_at` timestamps on all tables
- Due to the fact that we use PostgreSQL, all migrations should be written in raw SQL
- **DO NOT** use ORM-generated migrations in production environments
- **CRITICAL**: All monetary values must be stored as `BIGINT` (cents, not dollars)

#### Schema Conventions

Keep in mind that all tables should follow these conventions for consistency and maintainability:

- Primary keys should be UUIDs (use `gen_random_uuid()`)
- Foreign keys must have indexes for query performance
- All columns should be `NOT NULL` unless there's a documented reason for nullability
- Use `BIGINT` for monetary values (store cents, not dollars)
- Timestamps should use `TIMESTAMPTZ`, never `TIMESTAMP`
- Boolean columns should default to `false` unless there's a specific reason otherwise

For example, here's how a well-structured table should look:

```sql
CREATE TABLE users (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  email VARCHAR(255) NOT NULL UNIQUE,
  password_hash VARCHAR(255) NOT NULL,
  display_name VARCHAR(100) NOT NULL,
  balance_cents BIGINT NOT NULL DEFAULT 0,
  is_active BOOLEAN NOT NULL DEFAULT true,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_users_email ON users(email);
CREATE INDEX idx_users_active ON users(is_active) WHERE is_active = true;
```

Here's another example for a related table:

```sql
CREATE TABLE user_sessions (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  token_hash VARCHAR(255) NOT NULL,
  expires_at TIMESTAMPTZ NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_sessions_user ON user_sessions(user_id);
CREATE INDEX idx_sessions_token ON user_sessions(token_hash);
```

---

## Testing

### Philosophy

It is important to understand that we believe in testing behavior, not implementation details. In the event that a test is tightly coupled to implementation details, it should be refactored to test observable behavior instead.

### Rules

- **MUST** write tests for all new features and bug fixes
- **ALWAYS** use descriptive test names that explain the expected behavior
- **NEVER** mock the database — use the test database with transactions that rollback
- Prior to merging, all tests must pass in CI with no exceptions
- As well as unit tests, integration tests should be written for all API endpoints
- **DO NOT** use snapshot tests for API responses — they break too easily
- **CRITICAL**: Test coverage must not decrease with any PR

### Test Structure

Please note that all tests should follow the Arrange-Act-Assert pattern for consistency:

```typescript
describe('UserService', () => {
  describe('getUser', () => {
    it('returns the user when found by ID', async () => {
      // Arrange
      const user = await createTestUser({ email: 'test@example.com' });

      // Act
      const result = await userService.getUser(user.id);

      // Assert
      expect(result).toEqual(expect.objectContaining({
        email: 'test@example.com',
      }));
    });

    it('returns null when user is not found', async () => {
      // Arrange & Act
      const result = await userService.getUser('nonexistent-id');

      // Assert
      expect(result).toBeNull();
    });
  });
});
```

Here's another example showing integration test patterns:

```typescript
describe('POST /api/v1/users', () => {
  it('creates a new user and returns 201', async () => {
    const response = await request(app)
      .post('/api/v1/users')
      .send({ email: 'new@example.com', name: 'New User' })
      .expect(201);

    expect(response.body.data).toMatchObject({
      email: 'new@example.com',
    });
  });

  it('returns 400 when email is missing', async () => {
    const response = await request(app)
      .post('/api/v1/users')
      .send({ name: 'No Email User' })
      .expect(400);

    expect(response.body.errors[0].field).toBe('email');
  });
});
```

---

## API Design

### REST Conventions

For the purpose of consistency across all endpoints, all API endpoints should follow these REST conventions:

| Method | Path | Description |
|--------|------|-------------|
| GET | /api/v1/users | List users (paginated) |
| GET | /api/v1/users/:id | Get single user |
| POST | /api/v1/users | Create user |
| PATCH | /api/v1/users/:id | Update user (partial) |
| DELETE | /api/v1/users/:id | Soft delete user |

### Response Format

It is important to note that all API responses should follow this standardized format:

```json
{
  "data": { "id": "uuid", "email": "user@example.com" },
  "meta": {
    "page": 1,
    "per_page": 20,
    "total": 100
  },
  "errors": null
}
```

For error responses, the format should be:

```json
{
  "data": null,
  "meta": null,
  "errors": [
    {
      "code": "VALIDATION_ERROR",
      "message": "Email is required",
      "field": "email"
    }
  ]
}
```

### Important API Rules

- **ALWAYS** version your APIs (e.g., `/api/v1/...`)
- **NEVER** expose internal IDs or implementation details in API responses
- **MUST** return appropriate HTTP status codes for all endpoints
- **DO NOT** use 200 for errors — use proper 4xx/5xx status codes
- Rate limiting is **REQUIRED** for all public endpoints (100 requests/minute default)
- **ALWAYS** include pagination for list endpoints (default: 20 items per page)
- **MUST** validate all request bodies against JSON schemas

---

## Deployment

### Environment Configuration

It is recommended that all environment-specific configuration be managed through environment variables. Make sure to never commit `.env` files to the repository under any circumstances.

### CI/CD Pipeline

Our CI/CD pipeline is configured as follows:

1. **Lint** — Run ESLint and TypeScript type checking
2. **Test** — Run all unit and integration tests with coverage reporting
3. **Build** — Compile TypeScript to JavaScript
4. **Security** — Run dependency vulnerability scan
5. **Deploy** — Push to staging first, then production after approval

### Important Deployment Rules

- **MUST** run database migrations before deploying new application code
- **NEVER** deploy directly to production without staging verification and sign-off
- **ALWAYS** create a rollback plan before deploying any breaking changes
- In order to avoid downtime, use blue-green deployment strategy
- **CRITICAL**: Never modify production database data directly — always use migrations
- **DO NOT** skip the staging environment for any reason, even "urgent" fixes
- **MUST** tag all production releases with semantic versioning

---

<!-- This section was added for reference on 2024-01-15 -->
## Additional Notes

As a final note, please remember that these guidelines are living documents. They should be updated as our practices evolve. If you have suggestions for improvements, please discuss them with the team before making changes to this document.

Keep in mind that consistency is more important than perfection. It is better to follow established patterns consistently than to introduce new patterns, even if they might be slightly better in isolation. Due to the fact that our codebase is large and maintained by multiple teams, consistency reduces cognitive load for everyone.

For the purpose of onboarding new team members, please make sure to share this document as part of the onboarding process. It is recommended that new developers read through this entire document before making their first contribution.
