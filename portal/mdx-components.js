export function useMDXComponents(components) {
  return {
    a: ({ href = '', target, rel, ...props }) => {
      const isExternal = /^https?:\/\//i.test(href);
      return (
        <a
          href={href}
          target={target ?? (isExternal ? '_blank' : undefined)}
          rel={rel ?? (isExternal ? 'noopener noreferrer' : undefined)}
          {...props}
        />
      );
    },
    ...components,
  };
}
