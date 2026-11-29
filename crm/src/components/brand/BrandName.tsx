interface BrandNameProps {
  className?: string;
}

/**
 * The product name as a two-tone wordmark: "Sara" in the text colour, "Lab" in
 * the brand orange (`.brand-name-accent`). The name is not translated, and it
 * reads as one word to screen readers.
 */
export default function BrandName({ className }: BrandNameProps) {
  return (
    <span className={className}>
      Sara<span className="brand-name-accent">Lab</span>
    </span>
  );
}
