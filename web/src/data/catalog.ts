import sourceCatalogue from "./catalogue.json";

export type CatalogueCategory = { id: string; name: string; summary: string; entries: string[] };
// Shared with the backend so every catalogued source has one canonical entry.
export const catalogue = sourceCatalogue as CatalogueCategory[];
export const catalogueCount = catalogue.reduce((total, category) => total + category.entries.length, 0);
