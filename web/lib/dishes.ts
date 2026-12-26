import type { Dish } from "./api";

/** "Masala Dosa (Large)" is a Masala Dosa in one of its sizes. */
export const baseName = (name: string) => name.replace(/\s*\(.*\)$/, "");
export const sizeName = (name: string) => name.match(/\((.*)\)$/)?.[1] ?? "Standard";
export const photo = (name: string) => `/dishes/${baseName(name).toLowerCase().replaceAll(" ", "-")}.webp`;

export type Group = { name: string; options: Dish[]; from: number; best: Dish };

/** One entry per kind of dish, with its sizes inside, best rated first. */
export function group(dishes: Dish[]): Group[] {
  const by = new Map<string, Dish[]>();
  for (const d of dishes) by.set(baseName(d.name), [...(by.get(baseName(d.name)) ?? []), d]);
  return [...by].map(([name, all]) => {
    const options = all.sort((a, b) => a.price - b.price || b.rating - a.rating);
    return { name, options, from: options[0].price, best: options.reduce((a, b) => (b.rating > a.rating ? b : a)) };
  }).sort((a, b) => b.best.rating - a.best.rating);
}

export const CUISINE_PHOTO: Record<string, string> = {
  "South Indian": "Masala Dosa", "North Indian": "Paneer Butter Masala", Biryani: "Veg Dum Biryani", Chinese: "Veg Hakka Noodles",
  "Street Food": "Pav Bhaji", Seafood: "Prawn Curry", Desserts: "Gulab Jamun", Healthy: "Quinoa Salad",
};
