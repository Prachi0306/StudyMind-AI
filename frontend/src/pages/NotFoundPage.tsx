import { FileQuestion } from 'lucide-react';
import { Link } from 'react-router-dom';
import { Button } from '@/components/ui/Button';
import { EmptyState } from '@/components/ui/EmptyState';

export function NotFoundPage() {
  return (
    <div className="py-12">
      <EmptyState
        icon={<FileQuestion className="h-5 w-5" aria-hidden="true" />}
        title="Page not found"
        description="The StudyMind AI route you requested does not exist."
        action={
          <Link to="/">
            <Button variant="primary">Return to Dashboard</Button>
          </Link>
        }
      />
    </div>
  );
}
