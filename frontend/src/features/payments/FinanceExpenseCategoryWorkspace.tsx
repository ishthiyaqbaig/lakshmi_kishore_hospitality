import { useCallback, useEffect, useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { apiRequest } from "@/lib/api/client";

type Category = {
  id: string;
  parent_id: string | null;
  name: string;
  is_active: boolean;
};

export function FinanceExpenseCategoryWorkspace({
  canView,
  canConfigure,
}: {
  canView: boolean;
  canConfigure: boolean;
}) {
  const [categories, setCategories] = useState<Category[]>([]);
  const [name, setName] = useState("");
  const [parentId, setParentId] = useState("");
  const [editingId, setEditingId] = useState("");
  const [editingName, setEditingName] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    if (!canView) return;
    try {
      const response = await apiRequest<Category[]>(
        "/finance/expense-categories/",
      );
      setCategories(Array.isArray(response.data) ? response.data : []);
    } catch {
      setError(
        "Expense categories could not be loaded. Check Finance category access.",
      );
    }
  }, [canView]);

  useEffect(() => {
    void load();
  }, [load]);

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    try {
      await apiRequest<Category>("/finance/expense-categories/", {
        method: "POST",
        body: JSON.stringify({
          name,
          ...(parentId ? { parent_id: parentId } : {}),
        }),
      });
      setName("");
      setParentId("");
      setNotice("Expense category saved.");
      await load();
    } catch {
      setError(
        "Expense category could not be saved. Check the name and Finance configuration access.",
      );
    }
  }

  async function update(category: Category, patch: Partial<Category>) {
    setError("");
    try {
      await apiRequest<Category>(
        `/finance/expense-categories/${category.id}/`,
        {
          method: "PATCH",
          body: JSON.stringify(patch),
        },
      );
      setEditingId("");
      setNotice("Expense category updated.");
      await load();
    } catch {
      setError(
        "Expense category could not be updated. Check its subcategories and Finance access.",
      );
    }
  }

  return (
    <div className="space-y-4">
      {error && (
        <p role="alert" className="text-sm text-red-700">
          {error}
        </p>
      )}
      {notice && (
        <p role="status" className="text-sm">
          {notice}
        </p>
      )}
      {canConfigure && (
        <Card className="space-y-3">
          <h3 className="font-semibold">
            Create expense category or subcategory
          </h3>
          <form className="grid gap-3 sm:grid-cols-2" onSubmit={save}>
            <label className="text-sm">
              Name
              <input
                required
                maxLength={120}
                value={name}
                onChange={(event) => setName(event.target.value)}
                className="mt-1 w-full rounded border p-2"
              />
            </label>
            <label className="text-sm">
              Parent category (optional)
              <select
                value={parentId}
                onChange={(event) => setParentId(event.target.value)}
                className="mt-1 w-full rounded border p-2"
              >
                <option value="">Top level category</option>
                {categories
                  .filter((item) => !item.parent_id && item.is_active)
                  .map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.name}
                    </option>
                  ))}
              </select>
            </label>
            <Button type="submit">Save category</Button>
          </form>
        </Card>
      )}
      {canView && (
        <Card className="space-y-3">
          <h3 className="font-semibold">Expense categories</h3>
          {categories.length === 0 ? (
            <p className="text-sm text-muted">
              No expense categories are configured.
            </p>
          ) : (
            <ul className="divide-y">
              {categories.map((category) => (
                <li
                  key={category.id}
                  className="flex flex-wrap items-center gap-2 py-2 text-sm"
                >
                  <span className="min-w-48 flex-1">
                    {category.parent_id ? `↳ ${category.name}` : category.name}{" "}
                    · {category.is_active ? "Active" : "Inactive"}
                  </span>
                  {canConfigure &&
                    (editingId === category.id ? (
                      <>
                        <input
                          aria-label={`Name for ${category.name}`}
                          value={editingName}
                          onChange={(event) =>
                            setEditingName(event.target.value)
                          }
                          className="rounded border p-1"
                        />
                        <Button
                          type="button"
                          onClick={() =>
                            void update(category, { name: editingName })
                          }
                        >
                          Save name
                        </Button>
                      </>
                    ) : (
                      <>
                        <Button
                          type="button"
                          onClick={() => {
                            setEditingId(category.id);
                            setEditingName(category.name);
                          }}
                        >
                          Edit name
                        </Button>
                        <Button
                          type="button"
                          onClick={() =>
                            void update(category, {
                              is_active: !category.is_active,
                            })
                          }
                        >
                          {category.is_active ? "Deactivate" : "Activate"}
                        </Button>
                      </>
                    ))}
                </li>
              ))}
            </ul>
          )}
        </Card>
      )}
    </div>
  );
}
