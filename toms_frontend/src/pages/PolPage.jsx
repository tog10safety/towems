import InventoryPage from "./InventoryPage.jsx";

/** POL is its own left-navigation resource, not an Inventory tab. */
export default function PolPage() {
  return <InventoryPage polOnly />;
}
