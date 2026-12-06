import * as RadixSwitch from '@radix-ui/react-switch';
import { cn } from '@/shared/lib/cn';

export function Switch({ className, ...props }: RadixSwitch.SwitchProps) {
  return (
    <RadixSwitch.Root
      className={cn('relative h-5 w-9 shrink-0 cursor-pointer rounded-full bg-line-2 transition-colors duration-150 data-[state=checked]:bg-leaf disabled:cursor-not-allowed disabled:opacity-40', className)}
      {...props}
    >
      <RadixSwitch.Thumb className="block size-4 translate-x-0.5 rounded-full bg-fg-1 transition-transform duration-150 ease-out data-[state=checked]:translate-x-[18px] data-[state=checked]:bg-bg-0" />
    </RadixSwitch.Root>
  );
}
