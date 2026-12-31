import "./studio.css";

export const metadata = {
  title: "Social Studio",
  description: "Manage project content, review drafts, and schedule posts.",
};

export default function RootLayout({ children }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
