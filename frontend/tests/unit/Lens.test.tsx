import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import Lens from "@/components/upload/Lens";

afterEach(() => vi.restoreAllMocks());

describe("Lens", () => {
  it("is a button that opens the file picker", () => {
    const click = vi.spyOn(HTMLInputElement.prototype, "click").mockImplementation(() => {});
    render(<Lens onFiles={() => {}} dragging={false} />);
    fireEvent.click(screen.getByRole("button", { name: /drop files here/i }));
    expect(click).toHaveBeenCalled();
  });

  it("passes chosen files on", () => {
    const onFiles = vi.fn();
    const { container } = render(<Lens onFiles={onFiles} dragging={false} />);
    const input = container.querySelector("input[type=file]") as HTMLInputElement;
    const f = new File(["x"], "a.pdf");
    fireEvent.change(input, { target: { files: [f] } });
    expect(onFiles).toHaveBeenCalledWith([f]);
  });

  it("dragging shows release label", () => {
    render(<Lens onFiles={() => {}} dragging />);
    expect(screen.getByText(/release to upload/i)).toBeInTheDocument();
  });

  it("reduced motion disables tilt", () => {
    vi.spyOn(window, "matchMedia").mockImplementation((q: string) => ({ matches: q.includes("reduce"), media: q,
      addEventListener() {}, removeEventListener() {} }) as unknown as MediaQueryList);
    render(<Lens onFiles={() => {}} dragging={false} />);
    const lens = screen.getByRole("button", { name: /drop files here/i });
    fireEvent.pointerMove(lens, { clientX: 10, clientY: 10 });
    expect(lens.style.transform).toBe("");
  });
});
